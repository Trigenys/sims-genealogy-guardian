"""Legacy and Modern read adapters and capture (issues #15, #16). Synthetic only.

A pass here says the adapter logic is consistent on a simulator. It says
nothing about a real build: that needs the in-game recipe on a copied save.
"""
import unittest

from contracts.snapshot import normalize_snapshot, scope, sha
from core.consistency import consistency
from game.adapters.base import UnionBitMap
from game.capabilities import LEGACY_ADAPTER, MODERN_ADAPTER, READ_EXPERIMENTAL
from game.capture import CaptureRefused, capture
from game.model import CaptureContext, opaque_id, sim_id, utc_timestamp
from game.source import ReadOnlyView
from game_sim import ALL_SURFACES, GAME_ABI, LEGACY_BUILD, MODERN_BUILD, SimulatedGame

CTX = CaptureContext('lineage-a', 'branch-main', 'Slot_00000002')
AT = '2026-12-15T20:00:00Z'
BITS = UnionBitMap({'tok.married': 'married', 'tok.divorced': 'divorced', 'tok.widowed': 'widowed'})


def family(build=LEGACY_BUILD, **kw):
    # 1+2 married parents of 3; 3 and 4 divorced; 4 has a purged parent 99.
    args = dict(
        sims=[1, 2, 3, 4],
        genealogy={3: [1, 2], 4: [99]},
        graph={3: [1, 2], 4: [99]},
        bits={1: [(2, 'tok.married'), (3, 'tok.friend')], 2: [(1, 'tok.married')],
              3: [(4, 'tok.divorced')], 4: [(3, 'tok.divorced')]},
    )
    args.update(kw)
    return SimulatedGame(build, **args)


def run(game, **kw):
    kw.setdefault('abi', GAME_ABI)
    kw.setdefault('union_bits', BITS)
    return capture(game, CTX, AT, **kw)


def codes(cap):
    return [a['code'] for a in cap.observation.anomalies]


class LegacyCaptureTests(unittest.TestCase):
    def test_reads_family_without_mutation(self):
        game = family()
        before = game.state_digest()
        cap = run(game)
        self.assertEqual(game.state_digest(), before)
        doc = cap.to_dict()
        self.assertEqual(doc['adapter_id'], LEGACY_ADAPTER)
        self.assertEqual(doc['mode'], READ_EXPERIMENTAL)
        self.assertFalse(doc['qualified'])
        self.assertFalse(doc['write_allowed'])
        self.assertTrue(doc['reads_ok'])
        self.assertEqual(doc['coverage'], 'unknown')   # never complete when not qualified
        self.assertEqual(doc['parents'], [dict(parent='1', child='3'), dict(parent='2', child='3'), dict(parent='99', child='4')])
        self.assertEqual(doc['unions'], [dict(a='1', b='2', state='married'), dict(a='3', b='4', state='divorced')])
        self.assertEqual(doc['unmapped_relationship_bits'], ['tok.friend'])
        self.assertIn('not_qualified_in_game', doc['source_notes'])

    def test_only_read_methods_called(self):
        game = family()
        run(game)
        self.assertTrue({c[0] for c in game.calls} <= set(ALL_SURFACES) | {'game_build'})

    def test_purged_parent_kept_as_evidence(self):
        cap = run(family())
        self.assertIn(dict(code='parent_not_loaded', parent='99', child='4'), cap.observation.anomalies)

    def test_no_marriage_inferred_from_children(self):
        game = family(bits={})
        doc = run(game).to_dict()
        self.assertEqual(doc['unions'], [])

    def test_without_bit_map_nothing_is_guessed(self):
        doc = run(family(), union_bits=UnionBitMap()).to_dict()
        self.assertEqual(doc['unions'], [])
        self.assertEqual(doc['unmapped_relationship_bits'], ['tok.divorced', 'tok.friend', 'tok.married'])

    def test_union_conflict_is_not_resolved(self):
        game = family(bits={1: [(2, 'tok.married')], 2: [(1, 'tok.widowed')]})
        cap = run(game)
        self.assertEqual(cap.to_dict()['unions'], [])
        self.assertIn('union_conflict', codes(cap))
        # Both states stay as evidence in the snapshot; the core flags them.
        findings = consistency(cap.to_snapshot_v2())['findings']
        self.assertIn(dict(code='ambiguous_union_state', a='1', b='2', states=['married', 'widowed']), findings)

    def test_one_sided_union_flagged(self):
        cap = run(family(bits={1: [(2, 'tok.married')]}))
        self.assertEqual(cap.to_dict()['unions'], [dict(a='1', b='2', state='married')])
        self.assertIn(dict(code='union_one_sided', a='1', b='2', seen_from='1'), cap.observation.anomalies)

    def test_more_than_two_parents_reported_not_dropped(self):
        cap = run(family(genealogy={3: [1, 2, 4]}))
        self.assertEqual(len([p for p in cap.observation.parents if p[1] == '3']), 3)
        self.assertIn(dict(code='more_than_two_parents', sim='3', count=3), cap.observation.anomalies)

    def test_self_parent_and_bad_ids(self):
        cap = run(family(genealogy={3: [3, 0, 'x']}))
        self.assertIn('self_parent', codes(cap))
        self.assertIn('invalid_sim_id', codes(cap))
        self.assertFalse(cap.observation.reads_ok)
        self.assertEqual(cap.coverage, 'partial')

    def test_read_error_marks_capture_partial(self):
        cap = run(family(failing={('genealogy_parents', 4)}))
        self.assertFalse(cap.to_dict()['reads_ok'])
        self.assertEqual(cap.to_snapshot_v2()['coverage'], 'partial')
        self.assertIn(dict(code='read_error', surface='genealogy_parents', sim='4', error='RuntimeError'),
                      cap.observation.anomalies)

    def test_digest_is_stable_and_order_independent(self):
        a = run(family())
        b = run(family(sims=[4, 3, 2, 1]))
        self.assertEqual(a.sha256(), b.sha256())

    def test_union_endpoint_not_loaded(self):
        cap = run(family(bits={1: [(77, 'tok.married')]}))
        self.assertIn(dict(code='union_endpoint_not_loaded', sim='1', other='77'), cap.observation.anomalies)

    def test_snapshot_v2_through_core_contract(self):
        snap = run(family()).to_snapshot_v2()
        self.assertEqual(snap, normalize_snapshot(snap))
        self.assertEqual((snap['lineage_id'], snap['branch_id'], snap['slot_id']),
                         ('lineage-a', 'branch-main', 'Slot_00000002'))
        self.assertEqual((snap['game_build'], snap['adapter_id'], snap['coverage']),
                         (LEGACY_BUILD, LEGACY_ADAPTER, 'unknown'))
        self.assertTrue(all(r['parent_type'] == 'unknown' for r in snap['relations'] if r['kind'] == 'parent'))
        # The purged parent 99 stays an observed endpoint, never a synthesized Sim.
        self.assertNotIn('99', snap['sims'])
        self.assertIn(dict(code='endpoint_not_observed', a='99', b='4', kind='parent'), consistency(snap)['findings'])

    def test_raw_capture_digest_kept_apart(self):
        cap = run(family())
        self.assertNotEqual(cap.sha256(), sha(cap.to_snapshot_v2()))
        self.assertIn('anomalies', cap.to_dict())

    def test_scope_identities_do_not_collide(self):
        a = capture(family(), CaptureContext('a/b', 'c', 'd'), AT, abi=GAME_ABI, union_bits=BITS).to_snapshot_v2()
        b = capture(family(), CaptureContext('a', 'b/c', 'd'), AT, abi=GAME_ABI, union_bits=BITS).to_snapshot_v2()
        self.assertNotEqual(scope(a), scope(b))
        self.assertNotEqual(sha(a), sha(b))


class ModernCaptureTests(unittest.TestCase):
    def test_graph_is_the_parent_source(self):
        cap = run(family(build=MODERN_BUILD, genealogy={3: [1, 2], 4: [99]}))
        self.assertEqual(cap.to_dict()['adapter_id'], MODERN_ADAPTER)
        self.assertNotIn('graph_genealogy_mismatch', codes(cap))

    def test_graph_and_genealogy_mismatch_reported(self):
        cap = run(family(build=MODERN_BUILD, graph={3: [1]}, genealogy={3: [1, 2], 4: [99]}))
        self.assertIn(dict(code='graph_genealogy_mismatch', sim='3', graph_only=[], genealogy_only=['2']),
                      cap.observation.anomalies)
        self.assertEqual(sorted(cap.observation.parents), [('1', '3')])

    def test_genealogy_surface_optional(self):
        game = family(build=MODERN_BUILD, surfaces=ALL_SURFACES - {'genealogy_parents'})
        cap = run(game)
        self.assertIn('genealogy_surface_absent', codes(cap))
        self.assertTrue(cap.observation.reads_ok)


class RefusalTests(unittest.TestCase):
    def test_modern_build_without_graph_refused(self):
        game = family(build=MODERN_BUILD, surfaces=ALL_SURFACES - {'family_graph_parents'})
        with self.assertRaises(CaptureRefused) as ctx:
            run(game)
        self.assertIn('missing_capabilities:read.family_graph', ctx.exception.report.reasons)

    def test_wrong_abi_refused(self):
        with self.assertRaises(CaptureRefused):
            run(family(), abi=('CPython', (3, 13)))

    def test_empty_game_cannot_be_probed(self):
        with self.assertRaises(CaptureRefused):
            run(family(sims=[]))


class ModelTests(unittest.TestCase):
    def test_sim_id_rules(self):
        self.assertEqual(sim_id(18446744073709551615), '18446744073709551615')
        for bad in [0, -1, 2 ** 64, True, '01', '1.0', 1.0, None]:
            with self.assertRaises(ValueError):
                sim_id(bad)

    def test_context_ids(self):
        for bad in ['', 'a b', 'é', 'x' * 257, 'a\n']:
            with self.assertRaises(ValueError):
                CaptureContext(bad, 'b', 's')

    def test_bad_timestamp(self):
        for bad in ['2026-12-15 20:00', '2026-02-31T00:00:00Z', '2026-12-15T20:00:00Z\n', '2026-13-01T00:00:00Z']:
            with self.assertRaises(ValueError, msg=repr(bad)):
                utc_timestamp(bad)
        with self.assertRaises(ValueError):
            capture(family(), CTX, '2026-12-15 20:00', abi=GAME_ABI)

    def test_opaque_id_fullmatch(self):
        with self.assertRaises(ValueError):
            opaque_id('lineage\n', 'lineage_id')

    def test_read_only_view(self):
        view = ReadOnlyView(family())
        with self.assertRaises(AttributeError):
            view._state
        with self.assertRaises(AttributeError):
            view.calls = []

    def test_bit_map_validation(self):
        with self.assertRaises(ValueError):
            UnionBitMap({'tok': 'engaged'})


if __name__ == '__main__':
    unittest.main()
