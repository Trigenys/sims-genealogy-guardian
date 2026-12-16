import unittest
from planning.preview import preview
from test_snapshot_contract import snap
from test_kinship import parent


def current(**changes):
    return snap(**dict(dict(captured_at_utc="2026-02-01T00:00:00Z",relations=[]),**changes))


class PreviewTests(unittest.TestCase):
    def test_candidate_not_executable(self):
        r=preview(snap(),current())
        self.assertEqual(len(r["candidates"]),1)
        self.assertFalse(r["executable"])
    def test_partial(self):
        r=preview(snap(),current(coverage="partial"))
        self.assertFalse(r["candidates"])
        self.assertIn("current_capture_incomplete",r["deferred"][0]["reasons"])
    def test_unknown_parent(self):
        r=preview(snap(relations=[parent("1","3","unknown")]),current())
        self.assertIn("parent_type_unknown",r["deferred"][0]["reasons"])
    def test_missing_sim(self):
        r=preview(snap(),current(sims=["3"]))
        self.assertIn("endpoint_missing",r["deferred"][0]["reasons"])
    def test_replacement_refused(self):
        r=preview(snap(),current(relations=[parent("2","3")]))
        self.assertIn("current_parent_differs",r["deferred"][0]["reasons"])
    def test_cycle(self):
        r=preview(snap(relations=[parent("1","2")]),current(relations=[parent("2","1")]))
        self.assertFalse(r["candidates"])
        self.assertIn("combined_ancestry_cycle",r["deferred"][0]["reasons"])
    def test_cross_build(self):
        r=preview(snap(),current(game_build="other"))
        self.assertFalse(r["candidates"])
    def test_no_union(self):
        old=snap(relations=[dict(kind="married",a="1",b="2",parent_type=None)])
        r=preview(old,current())
        self.assertEqual(r["candidates"],[])
        self.assertFalse(r["union_changes_proposed"])
    def test_scope_and_order(self):
        for other in (current(branch_id="other"),snap()):
            with self.assertRaises(ValueError): preview(snap(),other)
    def test_two_parent_limit(self):
        old=snap(sims=["1","2","3","4"],relations=[parent("1","4"),parent("2","4")])
        r=preview(old,current(sims=["1","2","3","4"],relations=[parent("3","4")]))
        self.assertFalse(r["candidates"])
        self.assertIn("parent_limit_or_competing_candidates",r["deferred"][0]["reasons"])
