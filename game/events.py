"""Lifecycle event capture (issue #18). Read-only, no global hook.

Two inputs, kept apart:
- hook events, given explicitly by a future qualified binding (load, save,
  birth, adoption, union change, death, purge). This module installs nothing.
  Each hook event carries a durable occurrence id from the binding and the UTC
  time it was observed, distinct from the in-game time. The hook event contract
  must be agreed with the core before any binding is wired.
- diff events, derived from two captures of the same slot in strict UTC order,
  same build and same adapter. A diff cannot tell a birth from an adoption or a
  move-in, nor a death from a purge, so it only says what changed. When the
  newer capture is not complete, a missing item is reported as not observed,
  never as removed. Each diff event is bound to both capture digests.

Hand-off to the evidence vault (#20): the recorder keeps events until the sink
returns. The sink must store a batch atomically and idempotently by event key:
if it stored the batch but then raised, the same keys come again and must be
accepted as already stored. The recorder only deduplicates within a bounded
window; durable deduplication belongs to the vault.
"""
from collections import OrderedDict

from .model import CaptureContext, UNION_STATES, opaque_id, sha256_of, sim_id, utc_timestamp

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
SIM_NOT_OBSERVED = 'sim_not_observed'
PARENT_LINK_ADDED = 'parent_link_added'
PARENT_LINK_REMOVED = 'parent_link_removed'
PARENT_LINK_NOT_OBSERVED = 'parent_link_not_observed'
UNION_STATE_CHANGED = 'union_state_changed'
UNION_NOT_OBSERVED = 'union_not_observed'

# kind -> (number of Sims, required detail keys)
_HOOK_SPEC = {
    ZONE_LOAD: (0, ()), SAVE: (0, ()),
    BIRTH: (1, ('parents',)), ADOPTION: (1, ('parents',)),
    UNION_CHANGE: (2, ('state',)), DEATH: (1, ()), PURGE: (1, ()),
}
_DIFF_SPEC = {
    SIM_APPEARED: (1, ()), SIM_DISAPPEARED: (1, ()), SIM_NOT_OBSERVED: (1, ()),
    PARENT_LINK_ADDED: (2, ()), PARENT_LINK_REMOVED: (2, ()), PARENT_LINK_NOT_OBSERVED: (2, ()),
    UNION_STATE_CHANGED: (2, ('before', 'after')), UNION_NOT_OBSERVED: (2, ('before',)),
}
_PAIR_KINDS = (UNION_CHANGE, UNION_STATE_CHANGED, UNION_NOT_OBSERVED)
_UNION_OR_NONE = UNION_STATES + ('none',)

RECORDED = 'recorded'
DUPLICATE = 'duplicate'
OTHER_CONTEXT = 'rejected_other_context'
FULL = 'rejected_pending_full'


class LifecycleEvent(object):
    """One event. `occurrence` makes two real occurrences of the same change distinct:
    a binding's durable id for a hook event, the pair of capture digests for a diff."""

    __slots__ = ('kind', 'source', 'context', 'sims', 'detail', 'observed_at_utc', 'occurrence', 'game_time')

    def __init__(self, kind, source, context, sims, detail, observed_at_utc, occurrence, game_time=None):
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
        if kind in _PAIR_KINDS:
            sims = tuple(sorted(sims, key=int))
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
        if source == HOOK:
            occurrence = opaque_id(occurrence, 'occurrence')
        else:
            if (not isinstance(occurrence, tuple) or len(occurrence) != 2
                    or not all(isinstance(d, str) and len(d) == 64 for d in occurrence)):
                raise ValueError('a diff event occurrence is the pair of capture digests')
            occurrence = '%s:%s' % occurrence
        self.kind, self.source, self.context = kind, source, context
        self.sims, self.detail, self.game_time = sims, detail, game_time
        self.observed_at_utc = utc_timestamp(observed_at_utc)
        self.occurrence = occurrence

    def _body(self):
        return dict(kind=self.kind, source=self.source, context=self.context.to_dict(),
                    sims=list(self.sims), detail=self.detail, game_time=self.game_time,
                    observed_at_utc=self.observed_at_utc, occurrence=self.occurrence,
                    qualified=False)

    def key(self):
        return sha256_of(self._body())

    def to_dict(self):
        body = self._body()
        body['key'] = self.key()
        return body


class EventRecorder(object):
    """Buffers events of one slot. Not thread-safe; the game loop is single-threaded."""

    def __init__(self, context, sink=None, max_pending=10000, recent_keys=10000):
        if not isinstance(context, CaptureContext):
            raise TypeError('context must be a CaptureContext')
        for name, value in (('max_pending', max_pending), ('recent_keys', recent_keys)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError('%s must be a positive integer' % name)
        self.context = context
        self.sink = sink
        self.max_pending = max_pending
        self.recent_keys = recent_keys
        self._pending = OrderedDict()   # key -> event
        self._recent = OrderedDict()    # keys handed to the sink, bounded window
        self.rejected = {OTHER_CONTEXT: 0, FULL: 0, DUPLICATE: 0}

    def record(self, event):
        if not isinstance(event, LifecycleEvent):
            raise TypeError('expected a LifecycleEvent')
        if event.context != self.context:
            self.rejected[OTHER_CONTEXT] += 1
            return OTHER_CONTEXT
        key = event.key()
        if key in self._pending or key in self._recent:
            self.rejected[DUPLICATE] += 1
            return DUPLICATE
        if len(self._pending) >= self.max_pending:
            self.rejected[FULL] += 1
            return FULL
        self._pending[key] = event
        return RECORDED

    @property
    def pending(self):
        return list(self._pending.values())

    def flush(self):
        """Hand pending events to the sink and drop them only once it returned.

        Without a sink nothing is handed over and nothing is dropped. If the
        sink raises, every event stays pending for a later retry.
        """
        if not self._pending or self.sink is None:
            return 0
        batch = list(self._pending.items())
        self.sink([event.to_dict() for _, event in batch])
        for key, _ in batch:
            del self._pending[key]
            self._recent[key] = True
        while len(self._recent) > self.recent_keys:
            self._recent.popitem(last=False)
        return len(batch)


def derive_events(previous, current):
    """Observed changes between two captures of one slot, as diff events."""
    if previous.context != current.context:
        raise ValueError('captures come from different lineages, branches or slots')
    if previous.archive_only or current.archive_only:
        raise ValueError('an archive-only capture has no chronology')
    if previous.captured_at_utc >= current.captured_at_utc:
        raise ValueError('captures must be in strict UTC order')
    if (previous.report.build, previous.report.adapter_id) != (current.report.build, current.report.adapter_id):
        raise ValueError('captures come from different builds or adapters')
    if previous.observation.has_coverage_gap() or current.observation.has_coverage_gap():
        raise ValueError('a partial capture cannot be diffed safely')
    ctx = current.context
    occurrence = (previous.sha256(), current.sha256())
    at = current.captured_at_utc
    removal_proven = current.coverage == 'complete'
    old, new = previous.observation, current.observation

    def event(kind, sims, detail=None):
        return LifecycleEvent(kind, DIFF, ctx, sims, detail, at, occurrence)

    events = []
    for sid in sorted(new.sims - old.sims, key=int):
        events.append(event(SIM_APPEARED, [sid]))
    for sid in sorted(old.sims - new.sims, key=int):
        events.append(event(SIM_DISAPPEARED if removal_proven else SIM_NOT_OBSERVED, [sid]))
    for parent, child in sorted(new.parents - old.parents):
        events.append(event(PARENT_LINK_ADDED, [parent, child]))
    for parent, child in sorted(old.parents - new.parents):
        events.append(event(PARENT_LINK_REMOVED if removal_proven else PARENT_LINK_NOT_OBSERVED, [parent, child]))
    for pair in sorted(set(old.unions) | set(new.unions)):
        before, after = old.unions.get(pair, 'none'), new.unions.get(pair, 'none')
        if before == after:
            continue
        if after == 'none' and not removal_proven:
            events.append(event(UNION_NOT_OBSERVED, pair, dict(before=before)))
        else:
            events.append(event(UNION_STATE_CHANGED, pair, dict(before=before, after=after)))
    return events
