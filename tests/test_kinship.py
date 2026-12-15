import unittest
from core.kinship import Kinship, diagnose
from test_snapshot_contract import snap

def parent(a,b,kind="biological"):
    return dict(kind="parent",a=a,b=b,parent_type=kind)

class KinshipTests(unittest.TestCase):
    def test_siblings(self):
        k=Kinship(snap(sims=["1","2","3","4","5","6"],relations=[parent("1","3"),parent("2","3"),parent("1","4"),parent("2","4"),parent("1","5"),parent("6","5")]))
        self.assertEqual([x["classification"] for x in k.profile("3")["siblings"]],["two_shared_parents","one_shared_parent_two_observed_each"])
    def test_adoption_and_purged_ancestor(self):
        k=Kinship(snap(sims=["3"],relations=[parent("1","3","adoptive")]))
        self.assertEqual(k.profile("3")["parents"],[dict(sim_id="1",parent_type="adoptive",present=False)])
    def test_cycle(self):
        with self.assertRaises(ValueError): Kinship(snap(relations=[parent("1","2"),parent("2","1")]))
    def test_incomplete_sibling_evidence(self):
        k=Kinship(snap(relations=[parent("1","2"),parent("1","3")]))
        self.assertEqual(k.profile("2")["siblings"][0]["classification"],"shared_parent_incomplete_or_extended")
    def test_deep(self):
        n=10001
        k=Kinship(snap(sims=[str(i) for i in range(1,n+1)],relations=[parent(str(i),str(i+1)) for i in range(1,n)]))
        self.assertEqual(k.profile(str(n))["ancestors"]["1"],10000)
    def test_unknown_coverage(self):
        result=diagnose(snap(),snap(coverage="partial",relations=[]))
        self.assertEqual(result["findings"][0]["status"],"unknown_coverage")
    def test_missing_parent(self):
        result=diagnose(snap(),snap(relations=[]))
        self.assertEqual(result["findings"][0]["status"],"review_parent_missing")
        self.assertFalse(result["repair_allowed"])
    def test_branch_isolation(self):
        with self.assertRaises(ValueError): diagnose(snap(),snap(branch_id="different"))
    def test_chronology(self):
        with self.assertRaises(ValueError): diagnose(snap(captured_at_utc="2026-02-01T00:00:00Z"),snap())
