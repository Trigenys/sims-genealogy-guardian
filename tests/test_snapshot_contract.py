import unittest
from contracts.snapshot import normalize_snapshot, decode, sha, migrate_v1, evidence_ref

def snap(**changes):
    data = dict(schema=2,lineage_id="L",branch_id="B",slot_id="S",game_build="fixture",adapter_id="fixture.v1",captured_at_utc="2026-01-01T00:00:00Z",coverage="complete",sims=["1","2","3"],relations=[dict(kind="parent",a="1",b="3",parent_type="adoptive")])
    data.update(changes)
    return data

class ContractTests(unittest.TestCase):
    def test_digest_order(self):
        self.assertEqual(sha(normalize_snapshot(snap())),sha(normalize_snapshot(snap(sims=["3","2","1","1"]))))
    def test_duplicate_keys(self):
        with self.assertRaises(ValueError): decode(b'{"schema":2,"schema":1}')
    def test_unknown_field(self):
        with self.assertRaises(ValueError): normalize_snapshot(snap(extra=True))
    def test_invalid_date(self):
        with self.assertRaises(ValueError): normalize_snapshot(snap(captured_at_utc="2026-02-31T00:00:00Z"))
    def test_evidence(self):
        self.assertEqual(evidence_ref(snap(),"parent","1","3")["relation"]["parent_type"],"adoptive")
        with self.assertRaises(ValueError): evidence_ref(snap(),"parent","2","3")
    def test_legacy_migration(self):
        old=dict(schema=1,lineage="L",sims=["1","3"],relations=[dict(kind="parent",a="1",b="3")])
        new=migrate_v1(old,lineage_id="L",branch_id="B",slot_id="S",game_build="fixture",adapter_id="fixture.v1",captured_at_utc="2026-01-01T00:00:00Z")
        self.assertEqual(new["coverage"],"unknown")
        self.assertEqual(new["relations"][0]["parent_type"],"unknown")
    def test_union_symmetry(self):
        row=dict(kind="married",a="3",b="1",parent_type=None)
        self.assertEqual(normalize_snapshot(snap(relations=[row]))["relations"][0]["a"],"1")
    def test_conflicting_parent_types(self):
        rows=snap()["relations"]+[dict(kind="parent",a="1",b="3",parent_type="biological")]
        with self.assertRaises(ValueError): normalize_snapshot(snap(relations=rows))

    def test_invalid_parent_type_is_controlled(self):
        for value in ([], {}, 3, None):
            with self.assertRaises(ValueError):
                normalize_snapshot(snap(relations=[dict(kind="parent", a="1", b="3", parent_type=value)]))
