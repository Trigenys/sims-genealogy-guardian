"""Lifecycle events (issue #18). Synthetic only."""
import unittest

from game import events as ev
from game.capture import capture
from game.model import CaptureContext
from test_game_capture import AT, BITS, CTX, family
from game_sim import GAME_ABI

OTHER = CaptureContext('lineage-a', 'branch-b', 'Slot_00000002')


def snap(game):
    return capture(game, CTX, AT, abi=GAME_ABI, union_bits=BITS)


class EventTests(unittest.TestCase):
    def test_hook_events_validated(self):
        ev.LifecycleEvent(ev.BIRTH, ev.HOOK, CTX, [5], dict(parents=[1, 2]), game_time=10)
        ev.LifecycleEvent(ev.ZONE_LOAD, ev.HOOK, CTX)
        bad = [
            (ev.BIRTH, ev.HOOK, [5], dict(parents=[5])),
            (ev.BIRTH, ev.HOOK, [5], {}),
            (ev.UNION_CHANGE, ev.HOOK, [1, 1], dict(state='married')),
            (ev.UNION_CHANGE, ev.HOOK, [1, 2], dict(state='engaged')),
            (ev.SIM_APPEARED, ev.HOOK, [1], {}),
            (ev.BIRTH, ev.DIFF, [1], dict(parents=[])),
            ('teleport', ev.HOOK, [], {}),
        ]
        for kind, source, sims, detail in bad:
            with self.assertRaises(ValueError, msg=kind):
                ev.LifecycleEvent(kind, source, CTX, sims, detail)
        for t in [-1, True, 1.5, '3']:
            with self.assertRaises(ValueError):
                ev.LifecycleEvent(ev.DEATH, ev.HOOK, CTX, [1], game_time=t)

    def test_union_pair_is_canonical(self):
        a = ev.LifecycleEvent(ev.UNION_CHANGE, ev.HOOK, CTX, [2, 1], dict(state='married'))
        b = ev.LifecycleEvent(ev.UNION_CHANGE, ev.HOOK, CTX, ['1', '2'], dict(state='married'))
        self.assertEqual(a.key(), b.key())

    def test_recorder_dedup_isolation_and_limit(self):
        out = []
        rec = ev.EventRecorder(CTX, sink=out.extend, max_pending=2)
        death = ev.LifecycleEvent(ev.DEATH, ev.HOOK, CTX, [3], game_time=7)
        self.assertEqual(rec.record(death), ev.RECORDED)
        self.assertEqual(rec.record(ev.LifecycleEvent(ev.DEATH, ev.HOOK, CTX, ['3'], game_time=7)), ev.DUPLICATE)
        self.assertEqual(rec.record(ev.LifecycleEvent(ev.DEATH, ev.HOOK, OTHER, [3])), ev.OTHER_CONTEXT)
        self.assertEqual(rec.record(ev.LifecycleEvent(ev.SAVE, ev.HOOK, CTX)), ev.RECORDED)
        self.assertEqual(rec.record(ev.LifecycleEvent(ev.PURGE, ev.HOOK, CTX, [4])), ev.FULL)
        self.assertEqual(rec.rejected, {ev.OTHER_CONTEXT: 1, ev.FULL: 1, ev.DUPLICATE: 1})
        self.assertEqual(rec.flush(), 2)
        self.assertEqual([e['kind'] for e in out], [ev.DEATH, ev.SAVE])
        self.assertTrue(all(e['qualified'] is False for e in out))
        # Already flushed events stay deduplicated for the session.
        self.assertEqual(rec.record(death), ev.DUPLICATE)

    def test_failed_sink_keeps_events(self):
        def broken(batch):
            raise IOError('disk full')
        rec = ev.EventRecorder(CTX, sink=broken)
        rec.record(ev.LifecycleEvent(ev.SAVE, ev.HOOK, CTX))
        with self.assertRaises(IOError):
            rec.flush()
        self.assertEqual(len(rec.pending), 1)

    def test_diff_events(self):
        before = snap(family())
        after = snap(family(sims=[1, 2, 3, 5], genealogy={3: [1, 2], 5: [3]},
                            bits={1: [(2, 'tok.widowed')], 2: [(1, 'tok.widowed')]}))
        got = [(e.kind, e.sims, e.detail) for e in ev.derive_events(before, after)]
        self.assertEqual(got, [
            (ev.SIM_APPEARED, ('5',), {}),
            (ev.SIM_DISAPPEARED, ('4',), {}),
            (ev.PARENT_LINK_ADDED, ('3', '5'), {}),
            (ev.PARENT_LINK_REMOVED, ('99', '4'), {}),
            (ev.UNION_STATE_CHANGED, ('1', '2'), dict(before='married', after='widowed')),
            (ev.UNION_STATE_CHANGED, ('3', '4'), dict(before='divorced', after='none')),
        ])

    def test_diff_refuses_other_slot_or_partial_capture(self):
        a = snap(family())
        other = capture(family(), OTHER, AT, abi=GAME_ABI, union_bits=BITS)
        with self.assertRaises(ValueError):
            ev.derive_events(a, other)
        partial = snap(family(failing={('relationship_bits', 4)}))
        with self.assertRaises(ValueError):
            ev.derive_events(a, partial)


if __name__ == '__main__':
    unittest.main()
