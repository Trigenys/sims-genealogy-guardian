"""Lifecycle events (issue #18). Synthetic only."""
import unittest

from game import events as ev
from game.capabilities import QUALIFIED, CapabilityMatrix, LEGACY_ADAPTER
from game.capture import capture
from game.model import CaptureContext
from test_game_capture import BITS, CTX, family
from game_sim import GAME_ABI, LEGACY_BUILD

OTHER = CaptureContext('lineage-a', 'branch-b', 'Slot_00000002')
T1, T2 = '2026-12-15T20:00:00Z', '2026-12-15T21:00:00Z'
QUALIFIED_MATRIX = CapabilityMatrix.from_json(dict(schema=1, entries=[dict(
    build=LEGACY_BUILD, adapter_id=LEGACY_ADAPTER, status=QUALIFIED,
    capabilities=['read.genealogy_parents', 'read.relationship_bits', 'read.sim_ids'], evidence=['fixture-only'])]))


def snap(game, at=T1, ctx=CTX, matrix=None):
    return capture(game, ctx, at, abi=GAME_ABI, union_bits=BITS, matrix=matrix)


def hook(kind, sims=(), detail=None, occurrence='occ-1', at=T1, ctx=CTX, game_time=None):
    return ev.LifecycleEvent(kind, ev.HOOK, ctx, sims, detail, at, occurrence, game_time)


class EventTests(unittest.TestCase):
    def test_hook_events_validated(self):
        hook(ev.BIRTH, [5], dict(parents=[1, 2]), game_time=10)
        hook(ev.ZONE_LOAD)
        bad = [
            dict(kind=ev.BIRTH, sims=[5], detail=dict(parents=[5])),
            dict(kind=ev.BIRTH, sims=[5], detail={}),
            dict(kind=ev.UNION_CHANGE, sims=[1, 1], detail=dict(state='married')),
            dict(kind=ev.UNION_CHANGE, sims=[1, 2], detail=dict(state='engaged')),
            dict(kind=ev.SIM_APPEARED, sims=[1]),
            dict(kind='teleport'),
            dict(kind=ev.DEATH, sims=[1], occurrence=''),
            dict(kind=ev.DEATH, sims=[1], occurrence='a b'),
            dict(kind=ev.DEATH, sims=[1], at='2026-02-30T00:00:00Z'),
        ]
        for args in bad:
            with self.assertRaises(ValueError, msg=str(args)):
                hook(**args)
        with self.assertRaises(ValueError):
            ev.LifecycleEvent(ev.SIM_APPEARED, ev.DIFF, CTX, [1], None, T1, 'not-a-digest-pair')
        for t in [-1, True, 1.5, '3']:
            with self.assertRaises(ValueError):
                hook(ev.DEATH, [1], game_time=t)

    def test_union_pair_is_canonical(self):
        a = hook(ev.UNION_CHANGE, [2, 1], dict(state='married'))
        b = hook(ev.UNION_CHANGE, ['1', '2'], dict(state='married'))
        self.assertEqual(a.key(), b.key())

    def test_two_occurrences_stay_distinct(self):
        # Same Sim, same detail, same game time: two real occurrences need two keys.
        first = hook(ev.UNION_CHANGE, [1, 2], dict(state='married'), occurrence='occ-1', game_time=5)
        again = hook(ev.UNION_CHANGE, [1, 2], dict(state='married'), occurrence='occ-2', game_time=5)
        later = hook(ev.UNION_CHANGE, [1, 2], dict(state='married'), occurrence='occ-1', at=T2, game_time=5)
        self.assertEqual(len({first.key(), again.key(), later.key()}), 3)

    def test_recorder_dedup_isolation_and_limit(self):
        out = []
        rec = ev.EventRecorder(CTX, sink=out.extend, max_pending=2)
        death = hook(ev.DEATH, [3], game_time=7)
        self.assertEqual(rec.record(death), ev.RECORDED)
        self.assertEqual(rec.record(hook(ev.DEATH, ['3'], game_time=7)), ev.DUPLICATE)
        self.assertEqual(rec.record(hook(ev.DEATH, [3], ctx=OTHER)), ev.OTHER_CONTEXT)
        self.assertEqual(rec.record(hook(ev.SAVE, occurrence='occ-save')), ev.RECORDED)
        self.assertEqual(rec.record(hook(ev.PURGE, [4])), ev.FULL)
        self.assertEqual(rec.rejected, {ev.OTHER_CONTEXT: 1, ev.FULL: 1, ev.DUPLICATE: 1})
        self.assertEqual(rec.flush(), 2)
        self.assertEqual([e['kind'] for e in out], [ev.DEATH, ev.SAVE])
        self.assertEqual(out[0]['key'], death.key())
        self.assertTrue(all(e['qualified'] is False for e in out))
        self.assertEqual(rec.record(death), ev.DUPLICATE)

    def test_dedup_window_is_bounded(self):
        rec = ev.EventRecorder(CTX, sink=lambda batch: None, recent_keys=2)
        for i in range(5):
            rec.record(hook(ev.SAVE, occurrence='occ-%d' % i))
            rec.flush()
        self.assertEqual(len(rec._recent), 2)

    def test_flush_without_sink_keeps_events(self):
        rec = ev.EventRecorder(CTX)
        rec.record(hook(ev.SAVE))
        self.assertEqual(rec.flush(), 0)
        self.assertEqual(len(rec.pending), 1)

    def test_failed_sink_keeps_events(self):
        def broken(batch):
            raise IOError('disk full')
        rec = ev.EventRecorder(CTX, sink=broken)
        rec.record(hook(ev.SAVE))
        with self.assertRaises(IOError):
            rec.flush()
        self.assertEqual(len(rec.pending), 1)

    def later_family(self):
        return family(sims=[1, 2, 3, 5], genealogy={3: [1, 2], 5: [3]},
                      bits={1: [(2, 'tok.widowed')], 2: [(1, 'tok.widowed')]})

    def test_diff_on_unqualified_captures_says_not_observed(self):
        before, after = snap(family()), snap(self.later_family(), T2)
        events = ev.derive_events(before, after)
        got = [(e.kind, e.sims, e.detail) for e in events]
        self.assertEqual(got, [
            (ev.SIM_APPEARED, ('5',), {}),
            (ev.SIM_NOT_OBSERVED, ('4',), {}),
            (ev.PARENT_LINK_ADDED, ('3', '5'), {}),
            (ev.PARENT_LINK_NOT_OBSERVED, ('99', '4'), {}),
            (ev.UNION_STATE_CHANGED, ('1', '2'), dict(before='married', after='widowed')),
            (ev.UNION_NOT_OBSERVED, ('3', '4'), dict(before='divorced')),
        ])
        self.assertTrue(all(e.occurrence == '%s:%s' % (before.sha256(), after.sha256()) for e in events))
        self.assertTrue(all(e.observed_at_utc == T2 for e in events))

    def test_diff_on_complete_captures_says_removed(self):
        before = snap(family(), matrix=QUALIFIED_MATRIX)
        after = snap(self.later_family(), T2, matrix=QUALIFIED_MATRIX)
        kinds = [e.kind for e in ev.derive_events(before, after)]
        self.assertIn(ev.SIM_DISAPPEARED, kinds)
        self.assertIn(ev.PARENT_LINK_REMOVED, kinds)

    def test_relink_after_removal_is_a_new_event(self):
        a, b, c = snap(family()), snap(family(genealogy={3: [1], 4: [99]}), T2), \
            snap(family(), '2026-12-15T22:00:00Z')
        first = ev.derive_events(a, b)
        relink = [e for e in ev.derive_events(b, c) if e.kind == ev.PARENT_LINK_ADDED]
        self.assertEqual(len(relink), 1)
        self.assertNotIn(relink[0].key(), {e.key() for e in first})

    def test_diff_refusals(self):
        a = snap(family())
        cases = [
            snap(family(), T2, ctx=OTHER),                            # other slot
            snap(family(failing={('relationship_bits', 4)}), T2),     # partial
            snap(family(), T1),                                       # same time
            snap(family(), '2026-12-15T19:00:00Z'),                   # inverted
            snap(family(build='1.120.250.1021'), T2),                 # other build
        ]
        for i, later in enumerate(cases):
            with self.assertRaises(ValueError, msg=str(i)):
                ev.derive_events(a, later)


if __name__ == '__main__':
    unittest.main()
