import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from evidence.vault import Vault
from test_snapshot_contract import snap

class VaultTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "evidence.db"
        self.v = Vault(self.path)
        self.identity = ("L","B","S")

    def test_persistence_idempotence(self):
        d = self.v.append(snap())
        self.assertEqual(self.v.append(snap()), d)
        self.assertEqual(len(Vault(self.path).history(identity=self.identity)),1)
        self.assertEqual(self.v.get(d,identity=self.identity)["schema"],2)

    def test_scope_isolation(self):
        d = self.v.append(snap(branch_id="other"))
        self.assertEqual(self.v.history(identity=self.identity),[])
        with self.assertRaises(KeyError): self.v.get(d,identity=self.identity)

    def test_order(self):
        self.v.append(snap(captured_at_utc="2026-02-01T00:00:00Z"))
        self.v.append(snap())
        rows = self.v.history(identity=self.identity)
        self.assertEqual(rows[0][1]["captured_at_utc"],"2026-01-01T00:00:00Z")

    def test_tampering(self):
        d = self.v.append(snap())
        with closing(sqlite3.connect(str(self.path))) as db, db:
            db.execute("UPDATE snapshots SET captured=? WHERE digest=?",("2026-02-01T00:00:00Z",d))
        with self.assertRaises(ValueError): self.v.get(d,identity=self.identity)

    def test_failed_validation_no_append(self):
        with self.assertRaises(ValueError): self.v.append(snap(schema=999))
        self.assertEqual(self.v.history(identity=self.identity),[])
