import copy
import unittest
from uuid import uuid4

from planning.simulation import review_draft, verify_draft, simulate, candidate_baseline
from test_snapshot_contract import snap
from test_kinship import parent
from test_recovery_preview import current


def op(kind,a,b,before,after,intent="manual_edit"):
    return dict(op_id=str(uuid4()),kind=kind,a=a,b=b,before=before,after=after,
                evidence_refs=["0"*64],intent=intent)


class PlanSimulationTests(unittest.TestCase):
    def test_draft_deterministic_and_unexecutable(self):
        old,now = snap(),current()
        draft = review_draft(old,now)
        self.assertEqual(draft,review_draft(old,now))
        self.assertFalse(draft["executable"])
        self.assertFalse(draft["native_projection_qualified"])
        self.assertEqual(verify_draft(draft,old,now),draft["candidate_sha256"])
        self.assertEqual(draft["simulation"]["parents"],[["1","3"]])

    def test_changed_plan_or_evidence_refuses(self):
        old,now=snap(),current()
        draft=review_draft(old,now)
        changed=copy.deepcopy(draft)
        changed["plan_candidate"]["operations"][0]["a"]="2"
        with self.assertRaises(ValueError):
            verify_draft(changed,old,now)
        with self.assertRaises(ValueError):
            verify_draft(draft,snap(captured_at_utc="2025-12-01T00:00:00Z"),now)

    def test_baseline_time_excluded_but_state_bound(self):
        self.assertEqual(candidate_baseline(snap()),candidate_baseline(snap(captured_at_utc="2026-03-01T00:00:00Z")))
        self.assertNotEqual(candidate_baseline(snap()),candidate_baseline(snap(branch_id="elsewhere")))
        self.assertNotEqual(candidate_baseline(snap()),candidate_baseline(snap(relations=[])))

    def test_incomplete_and_conflict_no_plan(self):
        self.assertIsNone(review_draft(snap(),current(coverage="unknown"))["plan_candidate"])
        self.assertIsNone(review_draft(snap(),current(relations=[parent("2","3")]))["plan_candidate"])

    def test_intermediate_cycle_even_when_final_acyclic(self):
        old=snap(relations=[parent("1","2")])
        add=op("add_parent","2","1",False,True)
        remove=op("remove_parent","1","2",True,False)
        with self.assertRaisesRegex(ValueError,"cycle"):
            simulate(old,[add,remove])
        self.assertEqual(simulate(old,[remove,add])["parents"],[["2","1"]])

    def test_third_parent_then_remove_rejected(self):
        old=snap(sims=["1","2","3","4"],relations=[parent("1","4"),parent("2","4")])
        add=op("add_parent","3","4",False,True)
        remove=op("remove_parent","1","4",True,False)
        with self.assertRaisesRegex(ValueError,"limit"):
            simulate(old,[add,remove])
        self.assertEqual(simulate(old,[remove,add])["parents"],[["2","4"],["3","4"]])

    def test_union_explicit_manual_only(self):
        state=current()
        change=op("set_union_state","1","2","none","married",intent="restore")
        with self.assertRaises(ValueError):
            simulate(state,[change])
        change["intent"]="manual_edit"
        self.assertEqual(simulate(state,[change])["unions"],[dict(a="1",b="2",state="married")])
        change["before"]="widowed"
        with self.assertRaises(ValueError):
            simulate(state,[change])

    def test_missing_evidence_duplicate_and_wrong_precondition(self):
        change=op("add_parent","1","2",False,True)
        with self.assertRaises(ValueError):
            simulate(snap(),[change,change])
        change["evidence_refs"]=[]
        with self.assertRaises(ValueError):
            simulate(snap(),[change])
        with self.assertRaises(ValueError):
            simulate(snap(),[op("add_parent","1","3",False,True)])

    def test_malformed_operation(self):
        for change in [op("add_parent","1","2",0,True),op("add_parent","1","9",False,True),
                       op("set_union_state","2","1","none","married")]:
            with self.assertRaises(ValueError):
                simulate(snap(),[change])
