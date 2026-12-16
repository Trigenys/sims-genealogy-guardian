"""Compatibility Engine and capability matrix (issue #17). Synthetic only."""
import json
import os
import tempfile
import unittest

from game import capabilities as cap
from game.build import LEGACY, MODERN, UNKNOWN, parse_build
from game_sim import GAME_ABI, LEGACY_BUILD, MODERN_BUILD

LEGACY_CAPS = {cap.READ_SIM_IDS, cap.READ_GENEALOGY, cap.READ_RELBITS}
MODERN_CAPS = {cap.READ_SIM_IDS, cap.READ_FAMILY_GRAPH, cap.READ_RELBITS}


def matrix(*rows):
    return cap.CapabilityMatrix.from_json(dict(schema=1, entries=[
        dict(build=b, adapter_id=a, status=s, capabilities=sorted(c), evidence=list(e)) for b, a, s, c, e in rows]))


class BuildTests(unittest.TestCase):
    def test_families(self):
        self.assertEqual(parse_build(LEGACY_BUILD).family, LEGACY)
        self.assertEqual(parse_build(MODERN_BUILD).family, MODERN)
        self.assertEqual(parse_build('1.121.342').family, MODERN)
        self.assertEqual(parse_build('1.121.341.9999').family, LEGACY)
        self.assertEqual(parse_build('1.122.0').family, MODERN)

    def test_unusual_builds_are_unknown(self):
        for raw in ['1.121', 'v1.121.342', '1.121.342.1020-beta', '01.121.342', 'abc']:
            self.assertEqual(parse_build(raw).family, UNKNOWN, raw)

    def test_invalid_build_input(self):
        for raw in [None, 1121342, '', ' 1.121.342', 'x' * 65]:
            with self.assertRaises(ValueError):
                parse_build(raw)


class AssessTests(unittest.TestCase):
    def test_no_build_is_qualified_by_default(self):
        shipped = cap.CapabilityMatrix.load(os.path.join(os.path.dirname(cap.__file__), 'capability-matrix.json'))
        self.assertEqual(shipped.builds(), [])
        r = cap.assess(LEGACY_BUILD, LEGACY_CAPS, matrix=shipped, abi=GAME_ABI)
        self.assertEqual((r.mode, r.adapter_id), (cap.READ_EXPERIMENTAL, cap.LEGACY_ADAPTER))
        self.assertIn('build_not_in_matrix', r.reasons)
        self.assertFalse(r.qualified)
        self.assertFalse(r.to_dict()['write_allowed'])

    def test_modern_family_picks_modern_adapter(self):
        r = cap.assess(MODERN_BUILD, MODERN_CAPS, abi=GAME_ABI)
        self.assertEqual(r.adapter_id, cap.MODERN_ADAPTER)

    def test_missing_read_surface_refuses(self):
        r = cap.assess(MODERN_BUILD, LEGACY_CAPS, abi=GAME_ABI)
        self.assertEqual(r.mode, cap.REFUSE)
        self.assertIn('missing_capabilities:read.family_graph', r.reasons)

    def test_unknown_family_uses_probe_only(self):
        r = cap.assess('9.9', MODERN_CAPS, abi=GAME_ABI)
        self.assertEqual((r.mode, r.adapter_id), (cap.READ_EXPERIMENTAL, cap.MODERN_ADAPTER))
        both = cap.assess('9.9', LEGACY_CAPS | MODERN_CAPS, abi=GAME_ABI)
        self.assertEqual(both.mode, cap.REFUSE)
        self.assertIn('no_single_adapter_from_probe', both.reasons)
        none = cap.assess('9.9', {cap.READ_SIM_IDS}, abi=GAME_ABI)
        self.assertEqual(none.mode, cap.REFUSE)

    def test_qualified_needs_matrix_and_probe(self):
        m = matrix((LEGACY_BUILD, cap.LEGACY_ADAPTER, cap.QUALIFIED, LEGACY_CAPS, ['recette-15-a']))
        self.assertEqual(cap.assess(LEGACY_BUILD, LEGACY_CAPS, matrix=m, abi=GAME_ABI).mode, cap.READ_QUALIFIED)
        # A qualified build whose probe now fails is refused, not trusted.
        degraded = cap.assess(LEGACY_BUILD, {cap.READ_SIM_IDS}, matrix=m, abi=GAME_ABI)
        self.assertEqual(degraded.mode, cap.REFUSE)

    def test_incomplete_matrix_entry_stays_experimental(self):
        m = matrix((LEGACY_BUILD, cap.LEGACY_ADAPTER, cap.QUALIFIED, {cap.READ_SIM_IDS}, ['recette']))
        r = cap.assess(LEGACY_BUILD, LEGACY_CAPS, matrix=m, abi=GAME_ABI)
        self.assertEqual(r.mode, cap.READ_EXPERIMENTAL)

    def test_blocked_build_refuses(self):
        m = matrix((LEGACY_BUILD, cap.LEGACY_ADAPTER, cap.BLOCKED, LEGACY_CAPS, ['incident']))
        self.assertEqual(cap.assess(LEGACY_BUILD, LEGACY_CAPS, matrix=m, abi=GAME_ABI).mode, cap.REFUSE)

    def test_abi_mismatch_refuses(self):
        r = cap.assess(LEGACY_BUILD, LEGACY_CAPS, abi=('CPython', (3, 13)))
        self.assertEqual(r.mode, cap.REFUSE)
        self.assertIn('abi_not_supported', r.reasons)

    def test_unknown_capabilities_ignored(self):
        r = cap.assess(LEGACY_BUILD, LEGACY_CAPS | {'write.genealogy'}, abi=GAME_ABI)
        self.assertNotIn('write.genealogy', r.probed)
        self.assertIn('ignored_unknown_capabilities:write.genealogy', r.reasons)
        self.assertFalse(r.write_allowed)


class MatrixTests(unittest.TestCase):
    def bad(self, row):
        with self.assertRaises(ValueError):
            cap.CapabilityMatrix.from_json(dict(schema=1, entries=[row]))

    def row(self, **change):
        base = dict(build=LEGACY_BUILD, adapter_id=cap.LEGACY_ADAPTER, status=cap.UNQUALIFIED,
                    capabilities=sorted(LEGACY_CAPS), evidence=[])
        base.update(change)
        return base

    def test_rejects_write_capability(self):
        self.bad(self.row(capabilities=['write.genealogy']))

    def test_rejects_qualified_without_evidence(self):
        self.bad(self.row(status=cap.QUALIFIED))

    def test_rejects_inexact_build_unknown_adapter_and_fields(self):
        self.bad(self.row(build='1.121'))
        self.bad(self.row(adapter_id='legacy-write/1'))
        self.bad(dict(self.row(), extra=True))

    def test_rejects_duplicates_and_schema(self):
        with self.assertRaises(ValueError):
            cap.CapabilityMatrix.from_json(dict(schema=1, entries=[self.row(), self.row()]))
        with self.assertRaises(ValueError):
            cap.CapabilityMatrix.from_json(dict(schema=True, entries=[]))

    def test_load_size_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'm.json')
            with open(path, 'w') as f:
                f.write(json.dumps(dict(schema=1, entries=[])) + ' ' * (1024 * 1024))
            with self.assertRaises(ValueError):
                cap.CapabilityMatrix.load(path)


if __name__ == '__main__':
    unittest.main()
