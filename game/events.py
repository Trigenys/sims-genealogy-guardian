"""Lifecycle event capture (issue #18). Read-only, no global hook.

Two inputs, kept apart:
- hook events, given explicitly by a future qualified binding (load, save,
  birth, adoption, union change, death, purge). This module installs nothing:
  the binding decides where to listen and passes events in.
- diff events, derived from two complete captures of the same slot. A diff
  cannot tell a birth from an adoption or a move-in, nor a death from a purge,
  so it only says what changed (sim_appeared, parent_link_added, ...).

The recorder isolates one lineage/branch/slot, removes duplicates by a stable
key, refuses to grow past its pending limit instead of dropping silently, and
hands events to a sink. Durable storage belongs to the evidence vault (#20).
"""
from .model import CaptureContext, UNION_STATES, sha256_of, sim_id

HOOK = 'hook'
DIFF = 'diff'

ZONE_LOAD = 'zone_load'
SAVE = 'save'
BIRTH = 'birth'
ADOPTION = 'adoption'
UNION_CHANGE = 'union_change'
DEATH = 'death'
PURGE = 'purge'

SIM_APPEARED = 'sim_appeared'
SIM_DISAPPEARED = 'sim_disappeared'
PARENT_LINK_ADDED = 'parent_link_added'
PARENT_LINK_REMOVED = 'parent_link_removed'
UNION_STATE_CHANGED = 'union_state_changed'

# kind -> (number of Sims, allowed detail keys)
_HOOK_SPEC = {
    ZONE_LOAD: (0, ()), SAVE: (0, ()),
    BIRTH: (1, ('parents',)), ADOPTION: (1, ('parents',)),
    UNION_CHANGE: (2, ('state',)), DEATH: (1, ()), PURGE: (1, ()),
}
_DIFF_SPEC = {
    SIM_APPEARED: (1, ()), SIM_DISAPPEARED: (1, ()),
    PARENT_LINK_ADDED: (2, ()), PARENT_LINK_REMOVED: (2, ()),
    UNION_STATE_CHANGED: (2, ('before', 'after')),
}
_UNION_OR_NONE = UNION_STATES + ('none',)

RECORDED = 'recorded'
DUPLICATE = 'duplicate'
OTHER_CONTEXT = 'rejected_other_context'
FULL = 'rejected_pending_full'


class LifecycleEvent(object):
    __slots__ = ('kind', 'source', 'context', 'sims', 'detail', 'game_time')

    def __init__(self, kind, source, context, sims=(), detail=None, game_time=None):
        if source == HOOK:
            spec = _HOOK_SPEC.get(kind)
        elif source == DIFF:
            spec = _DIFF_SPEC.get(kind)
        else:
            raise ValueError('event source must be hook or diff')
        if spec is None:
            raise ValueError('unknown %s event kind %r' % (source, kind))
        if not isinstance(context, CaptureContext):
            raise TypeError('context must be a CaptureContext')
        count, keys = spec
        sims = tuple(sim_id(s) for s in sims)
        if len(sims) != count or len(set(sims)) != len(sims):
            raise ValueError('%s needs %d distinct Sims' % (kind, count))
        if kind in (UNION_CHANGE, UNION_STATE_CHANGED):
            sims = tuple(sorted(sims))
        detail = dict(detail or {})
        if set(detail) != set(keys):
            raise ValueError('%s detail must have exactly %s' % (kind, list(keys)))
        if 'parents' in detail:
            parents = sorted({sim_id(p) for p in detail['parents']}, key=int)
            if sims[0] in parents:
                raise ValueError('a Sim cannot be its own parent')
            detail['parents'] = parents
        for key in ('state', 'before', 'after'):
            if key in detail and detail[key] not in _UNION_OR_NONE:
                raise ValueError('unknown union state %r' % (detail[key],))
        if game_time is not None and (isinstance(game_time, bool) or not isinstance(game_time, int) or game_time < 0):
            raise ValueError('game_time must be a non-negative integer tick count or None')
        self.kind, self.source, self.context = kind, source, context
        self.sims, self.detail, self.game_time = sims, detail, game_time

    def to_dict(self):
        return dict(kind=self.kind, source=self.source, context=self.context.to_dict(),
                    sims=list(self.sims), detail=self.detail, game_time=self.game_time,
                    qualified=False)

    def key(self):
        return sha256_of(self.to_dict())


class EventRecorder(object):
    """Buffers events of one slot. Not thread-safe; the game loop is single-threaded."""

    def __init__(self, context, sink=None, max_pending=10000):
        if not isinstance(context, CaptureContext):
            raise TypeError('context must be a CaptureContext')
        if isinstance(max_pending, bool) or not isinstance(max_pending, int) or max_pending < 1:
            raise ValueError('max_pending must be a positive integer')
        self.context = context
        self.sink = sink
        self.max_pending = max_pending
        self._pending = []
        self._seen = set()
        self.rejected = {OTHER_CONTEXT: 0, FULL: 0, DUPLICATE: 0}

    def record(self, event):
        if not isinstance(event, LifecycleEvent):
            raise TypeError('expected a LifecycleEvent')
        if event.context != self.context:
            self.rejected[OTHER_CONTEXT] += 1
            return OTHER_CONTEXT
        key = event.key()
        if key in self._seen:
            self.rejected[DUPLICATE] += 1
            return DUPLICATE
        if len(self._pending) >= self.max_pending:
            self.rejected[FULL] += 1
            return FULL
        self._seen.add(key)
        self._pending.append(event)
        return RECORDED

    @property
    def pending(self):
        return list(self._pending)

    def flush(self):
        """Hand pending events to the sink. They stay pending if the sink fails."""
        if not self._pending:
            return 0
        batch = list(self._pending)
        if self.sink is not None:
            self.sink([event.to_dict() for event in batch])
        del self._pending[:len(batch)]
        return len(batch)


def derive_events(previous, current):
    """Changes between two complete captures of the same slot, as diff events."""
    if previous.context != current.context:
        raise ValueError('captures come from different lineages, branches or slots')
    if not (previous.observation.complete and current.observation.complete):
        raise ValueError('an incomplete capture cannot be diffed safely')
    ctx = current.context
    old, new = previous.observation, current.observation
    events = []
    for sid in sorted(new.sims - old.sims, key=int):
        events.append(LifecycleEvent(SIM_APPEARED, DIFF, ctx, [sid]))
    for sid in sorted(old.sims - new.sims, key=int):
        events.append(LifecycleEvent(SIM_DISAPPEARED, DIFF, ctx, [sid]))
    for parent, child in sorted(new.parents - old.parents):
        events.append(LifecycleEvent(PARENT_LINK_ADDED, DIFF, ctx, [parent, child]))
    for parent, child in sorted(old.parents - new.parents):
        events.append(LifecycleEvent(PARENT_LINK_REMOVED, DIFF, ctx, [parent, child]))
    for pair in sorted(set(old.unions) | set(new.unions)):
        before, after = old.unions.get(pair, 'none'), new.unions.get(pair, 'none')
        if before != after:
            events.append(LifecycleEvent(UNION_STATE_CHANGED, DIFF, ctx, pair,
                                         dict(before=before, after=after)))
    return events
