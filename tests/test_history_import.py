import unittest
import tempfile
from pathlib import Path
from evidence.vault import Vault
from test_snapshot_contract import snap
from core.consistency import transitions

class ImportHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.v=Vault(Path(self.tmp.name)/"vault.db")
        self.identity=("L","B","S")
    def test_batch_idempotent(self):
        data=[snap(),snap(captured_at_utc="2026-02-01T00:00:00Z")]
        self.assertEqual(self.v.import_history(data,identity=self.identity),self.v.import_history(data,identity=self.identity))
        self.assertEqual(len(self.v.history(identity=self.identity)),2)
    def test_atomic_scope_failure(self):
        with self.assertRaises(ValueError):
            self.v.import_history([snap(),snap(branch_id="other")],identity=self.identity)
        self.assertEqual(self.v.history(identity=self.identity),[])
    def test_atomic_malformed_failure(self):
        with self.assertRaises(ValueError):
            self.v.import_history([snap(),snap(schema=99)],identity=self.identity)
        self.assertEqual(self.v.history(identity=self.identity),[])
    def test_reconstruct_observation_deltas(self):
        self.v.import_history([snap(),snap(captured_at_utc="2026-02-01T00:00:00Z",relations=[])],identity=self.identity)
        rows=self.v.history(identity=self.identity)
        self.assertEqual(transitions(rows[0][1],rows[1][1])["changes"][0]["status"],"absent_in_complete_capture")
