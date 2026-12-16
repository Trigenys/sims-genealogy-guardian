import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from contracts.snapshot import canonical, sha
from evidence.vault import Vault, QuotaExceeded
from test_snapshot_contract import snap

IDENTITY = ("L", "B", "S")


class VaultLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "main.db"
        self.v = Vault(self.path)

    def pair(self):
        a = self.v.append(snap())
        b = self.v.append(snap(captured_at_utc="2026-02-01T00:00:00Z", relations=[]))
        return a,b

    def test_event_survives_reopen_and_retry(self):
        a,b = self.pair()
        digest = self.v.record_transition(a,b,identity=IDENTITY)
        newer = Vault(self.path)
        self.assertEqual(newer.record_transition(a,b,identity=IDENTITY),digest)
        rows = newer.events(identity=IDENTITY)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0][1]["changes"][0]["status"],"absent_in_complete_capture")
        self.assertFalse(rows[0][1]["events_inferred"])
        self.assertEqual(newer.audit(identity=IDENTITY),dict(snapshots=2,events=1,integrity="verified"))

    def test_multiple_occurrences_not_collapsed(self):
        a,b = self.pair()
        c = self.v.append(snap(captured_at_utc="2026-03-01T00:00:00Z"))
        d = self.v.append(snap(captured_at_utc="2026-04-01T00:00:00Z",relations=[]))
        first = self.v.record_transition(a,b,identity=IDENTITY)
        second = self.v.record_transition(c,d,identity=IDENTITY)
        self.assertNotEqual(first,second)
        self.assertEqual(len(self.v.events(identity=IDENTITY)),2)

    def test_refuse_wrong_scope_order_and_build(self):
        a,b = self.pair()
        other = self.v.append(snap(branch_id="other", captured_at_utc="2026-03-01T00:00:00Z"))
        other_build = self.v.append(snap(game_build="other", captured_at_utc="2026-03-01T00:00:00Z"))
        for previous,current,error in [(a,other,KeyError),(b,a,ValueError),(a,a,ValueError),(a,other_build,ValueError)]:
            with self.assertRaises(error):
                self.v.record_transition(previous,current,identity=IDENTITY)
        self.assertEqual(self.v.events(identity=IDENTITY),[])

    def test_partial_observation_not_removal(self):
        a = self.v.append(snap())
        b = self.v.append(snap(captured_at_utc="2026-02-01T00:00:00Z", coverage="partial", relations=[]))
        self.v.record_transition(a,b,identity=IDENTITY)
        self.assertEqual(self.v.events(identity=IDENTITY)[0][1]["changes"][0]["status"],"not_observed")

    def test_event_tamper(self):
        a,b = self.pair()
        d = self.v.record_transition(a,b,identity=IDENTITY)
        with closing(sqlite3.connect(str(self.path))) as db, db:
            db.execute("UPDATE observation_events SET payload=? WHERE digest=?",(b"{}",d))
        with self.assertRaises(ValueError):
            self.v.audit_all()
        with self.assertRaises(ValueError):
            self.v.record_transition(a,b,identity=IDENTITY)

    def test_quota_atomic_and_retry_free(self):
        limited = Vault(self.path,max_scope_rows=1)
        a = limited.append(snap())
        self.assertEqual(limited.append(snap()),a)
        with self.assertRaises(QuotaExceeded):
            limited.import_history([snap(),snap(captured_at_utc="2026-02-01T00:00:00Z")],identity=IDENTITY)
        self.assertEqual(len(limited.history(identity=IDENTITY)),1)
        self.assertEqual(limited.append(snap(branch_id="other")),sha(snap(branch_id="other")))

    def test_quota_no_partial_new_rows(self):
        limited = Vault(self.path,max_scope_rows=1)
        with self.assertRaises(QuotaExceeded):
            limited.import_history([snap(),snap(captured_at_utc="2026-02-01T00:00:00Z")],identity=IDENTITY)
        self.assertEqual(limited.history(identity=IDENTITY),[])

    def test_export_restore_retry_and_isolation(self):
        a,b = self.pair()
        self.v.record_transition(a,b,identity=IDENTITY)
        self.v.append(snap(branch_id="other"))
        raw = self.v.export_scope(identity=IDENTITY)
        recovered = Vault(self.root / "restored.db")
        self.assertEqual(recovered.restore_scope(raw,identity=IDENTITY),dict(snapshots=2,events=1))
        recovered.restore_scope(raw,identity=IDENTITY)
        self.assertEqual(recovered.export_scope(identity=IDENTITY),raw)
        self.assertEqual(recovered.history(identity=("L","other","S")),[])
        with self.assertRaises(ValueError):
            recovered.restore_scope(raw,identity=("L","other","S"))

    def test_corrupt_archive_rolls_back_everything(self):
        a,b = self.pair()
        self.v.record_transition(a,b,identity=IDENTITY)
        envelope = json.loads(self.v.export_scope(identity=IDENTITY))
        envelope["body"]["events"][0]["digest"] = "0"*64
        envelope["sha256"] = sha(envelope["body"])  # checksum alone is insufficient
        restored = Vault(self.root / "restored.db")
        with self.assertRaises(ValueError):
            restored.restore_scope(canonical(envelope),identity=IDENTITY)
        self.assertEqual(restored.history(identity=IDENTITY),[])

    def test_full_backup_and_no_overwrite(self):
        a,b = self.pair()
        self.v.record_transition(a,b,identity=IDENTITY)
        self.v.append(snap(branch_id="other"))
        target = self.root/"backup.db"
        proof = self.v.backup_to(target)
        self.assertEqual(proof, dict(scopes=2,snapshots=3,events=1,integrity="verified"))
        self.assertEqual(Vault(target).audit_all(),proof)
        with self.assertRaises(FileExistsError):
            self.v.backup_to(target)
        self.assertEqual(Vault(target).audit_all(),proof)

    def test_legacy_unversioned_vault_migrates_without_changes(self):
        old = self.root/"legacy.db"
        value = snap()
        with closing(sqlite3.connect(str(old))) as db, db:
            db.execute("CREATE TABLE snapshots (digest TEXT PRIMARY KEY, lineage TEXT NOT NULL, branch TEXT NOT NULL, slot TEXT NOT NULL, captured TEXT NOT NULL, payload BLOB NOT NULL)")
            db.execute("INSERT INTO snapshots VALUES (?,?,?,?,?,?)",(sha(value),)+IDENTITY+(value["captured_at_utc"],canonical(value)))
        migrated = Vault(old)
        self.assertEqual(migrated.get(sha(value),identity=IDENTITY),value)
        with closing(sqlite3.connect(str(old))) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],2)
        self.assertEqual(Vault(old).audit_all()["snapshots"],1)

    def test_future_schema_refused_without_downgrade(self):
        with closing(sqlite3.connect(str(self.path))) as db, db:
            db.execute("PRAGMA user_version=99")
        with self.assertRaises(ValueError):
            Vault(self.path)
        with closing(sqlite3.connect(str(self.path))) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],99)

    def test_crash_during_batch_keeps_prior_evidence(self):
        before = self.v.append(snap())
        # Kill the writer after its first INSERT but before COMMIT.
        code = """import os,sys
from evidence.vault import Vault
from contracts.snapshot import decode
class CrashingVault(Vault):
 def _charge(self,usage,size):
  super()._charge(usage,size)
  if usage[0] == 3: os._exit(91)
v=CrashingVault(sys.argv[1])
v.import_history(decode(sys.argv[2].encode()),identity=('L','B','S'))
"""
        data = canonical([snap(captured_at_utc="2026-02-01T00:00:00Z"),snap(captured_at_utc="2026-03-01T00:00:00Z")]).decode()
        result = subprocess.run([sys.executable,"-c",code,str(self.path),data],cwd=str(Path(__file__).resolve().parent.parent))
        self.assertEqual(result.returncode,91)
        self.assertEqual(Vault(self.path).history(identity=IDENTITY),[(before,snap())])
        self.assertEqual(Vault(self.path).audit_all()["snapshots"],1)
