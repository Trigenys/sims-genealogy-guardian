import unittest
from core.consistency import consistency, transitions
from test_snapshot_contract import snap
from test_kinship import parent

class ConsistencyTests(unittest.TestCase):
    def test_limit_and_cycle(self):
        r=consistency(snap(sims=["1","2","3","4"],relations=[parent("1","4"),parent("2","4"),parent("3","4"),parent("4","1")]))
        self.assertEqual({x["code"] for x in r["findings"]},{"native_parent_limit_exceeded","ancestry_cycle"})
    def test_union_ambiguity(self):
        rows=[dict(kind=k,a="1",b="2",parent_type=None) for k in ("married","divorced")]
        self.assertEqual(consistency(snap(relations=rows))["findings"][0]["code"],"ambiguous_union_state")
    def test_missing_endpoint(self):
        self.assertEqual(consistency(snap(sims=["3"]))["findings"][0]["code"],"endpoint_not_observed")
    def test_partial_loss_not_event(self):
        d=transitions(snap(),snap(captured_at_utc="2026-02-01T00:00:00Z",coverage="partial",relations=[]))
        self.assertEqual(d["changes"][0]["status"],"not_observed")
        self.assertFalse(d["events_inferred"])
    def test_complete_loss_not_event(self):
        d=transitions(snap(),snap(captured_at_utc="2026-02-01T00:00:00Z",relations=[]))
        self.assertEqual(d["changes"][0]["status"],"absent_in_complete_capture")
        self.assertFalse(d["events_inferred"])
    def test_same_time(self):
        with self.assertRaises(ValueError): transitions(snap(),snap(relations=[]))
    def test_other_slot(self):
        with self.assertRaises(ValueError): transitions(snap(),snap(slot_id="other",captured_at_utc="2026-02-01T00:00:00Z"))
