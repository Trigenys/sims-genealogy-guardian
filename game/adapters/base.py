"""Shared read logic for the Legacy and Modern adapters."""
from ..model import Observation, UNION_STATES, sim_id, union_key
from ..source import ReadOnlyView

MAX_PARENTS_V1 = 2


class UnionBitMap(object):
    """Maps opaque relationship bit tokens to union states.

    Empty by default on purpose: the real bit names must be confirmed on an
    exact build (#15, #16). Unmapped tokens are reported, never guessed, so an
    in-game capture also serves to discover them.
    """

    def __init__(self, mapping=None):
        mapping = dict(mapping or {})
        for token, state in mapping.items():
            if not isinstance(token, str) or not token:
                raise ValueError('bit token must be a non-empty string')
            if state not in UNION_STATES:
                raise ValueError('unknown union state %r' % (state,))
        self._mapping = mapping

    def state(self, token):
        return self._mapping.get(token)


class BaseReadAdapter(object):
    adapter_id = None
    parent_surface = None   # name of the ReadSource method used for parents

    def __init__(self, source, union_bits=None):
        self.source = ReadOnlyView(source)
        self.union_bits = union_bits or UnionBitMap()

    def read(self):
        obs = Observation()
        try:
            raw_ids = list(self.source.sim_ids())
        except Exception as error:  # the whole capture is unusable
            obs.reads_ok = False
            obs.anomaly('read_error', surface='sim_ids', error=type(error).__name__)
            return obs.freeze()
        for raw in raw_ids:
            try:
                obs.sims.add(sim_id(raw))
            except ValueError:
                obs.reads_ok = False
                obs.anomaly('invalid_sim_id', surface='sim_ids')
        union_sides = {}
        for sid in sorted(obs.sims, key=int):
            self._read_parents(obs, sid)
            self._read_bits(obs, sid, union_sides)
        self._settle_unions(obs, union_sides)
        self.extra_checks(obs)
        return obs.freeze()

    def parents_of(self, sid):
        return getattr(self.source, self.parent_surface)(int(sid))

    def _read_parents(self, obs, sid):
        try:
            raw_parents = list(self.parents_of(sid))
        except Exception as error:
            obs.reads_ok = False
            obs.anomaly('read_error', surface=self.parent_surface, sim=sid, error=type(error).__name__)
            return
        parents = set()
        for raw in raw_parents:
            try:
                parent = sim_id(raw)
            except ValueError:
                obs.reads_ok = False
                obs.anomaly('invalid_sim_id', surface=self.parent_surface, sim=sid)
                continue
            if parent == sid:
                obs.anomaly('self_parent', sim=sid)
                continue
            parents.add(parent)
        for parent in sorted(parents, key=int):
            obs.parents.add((parent, sid))
            if parent not in obs.sims:
                # Kept as evidence: a purged ancestor is not an error to fix.
                obs.anomaly('parent_not_loaded', parent=parent, child=sid)
        if len(parents) > MAX_PARENTS_V1:
            obs.anomaly('more_than_two_parents', sim=sid, count=len(parents))

    def _read_bits(self, obs, sid, union_sides):
        try:
            pairs = list(self.source.relationship_bits(int(sid)))
        except Exception as error:
            obs.reads_ok = False
            obs.anomaly('read_error', surface='relationship_bits', sim=sid, error=type(error).__name__)
            return
        for pair in pairs:
            try:
                other, token = pair
                other = sim_id(other)
            except (TypeError, ValueError):
                obs.reads_ok = False
                obs.anomaly('invalid_relationship_bit', sim=sid)
                continue
            if not isinstance(token, str) or not token:
                obs.reads_ok = False
                obs.anomaly('invalid_relationship_bit', sim=sid)
                continue
            state = self.union_bits.state(token)
            if state is None:
                obs.unmapped_bits.add(token)
                continue
            if other == sid:
                obs.anomaly('self_union', sim=sid)
                continue
            key = union_key(sid, other)
            if other not in obs.sims:
                obs.anomaly('union_endpoint_not_loaded', sim=sid, other=other)
            union_sides.setdefault(key, {}).setdefault(sid, set()).add(state)

    @staticmethod
    def _settle_unions(obs, union_sides):
        for key in sorted(union_sides):
            sides = union_sides[key]
            states = set()
            for side_states in sides.values():
                states |= side_states
            a, b = key
            if len(states) != 1:
                # Never pick one: the current union state is not a chronology.
                obs.union_conflicts[key] = sorted(states)
                obs.anomaly('union_conflict', a=a, b=b, states=sorted(states))
                continue
            state = states.pop()
            obs.unions[key] = state
            if len(sides) == 1:
                obs.anomaly('union_one_sided', a=a, b=b, seen_from=next(iter(sides)))

    def extra_checks(self, obs):
        """Hook for family-specific consistency checks. Read-only."""
