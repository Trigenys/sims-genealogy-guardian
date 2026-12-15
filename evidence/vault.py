"""Local evidence vault. No game save access and no mutation API."""
import sqlite3
from contextlib import closing
from contracts.snapshot import normalize_snapshot, canonical, sha, decode, scope


class Vault:
    def __init__(self, path):
        self.path = str(path)
        with closing(self._connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS snapshots (digest TEXT PRIMARY KEY, lineage TEXT NOT NULL, branch TEXT NOT NULL, slot TEXT NOT NULL, captured TEXT NOT NULL, payload BLOB NOT NULL)")
            db.execute("CREATE INDEX IF NOT EXISTS snapshot_scope ON snapshots(lineage, branch, slot, captured, digest)")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("PRAGMA busy_timeout=5000")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def append(self, snapshot):
        value = normalize_snapshot(snapshot)
        digest, raw = sha(value), canonical(value)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT payload FROM snapshots WHERE digest=?", (digest,)).fetchone()
            if existing is not None:
                if existing[0] != raw:
                    raise ValueError("stored evidence differs from digest")
            else:
                db.execute("INSERT INTO snapshots VALUES (?,?,?,?,?,?)", (digest,) + scope(value) + (value["captured_at_utc"], raw))
        return digest

    @staticmethod
    def _verify(row):
        digest, lineage, branch, slot, captured, raw = row
        snapshot = normalize_snapshot(decode(raw))
        if sha(snapshot) != digest or canonical(snapshot) != raw or scope(snapshot) != (lineage, branch, slot) or snapshot["captured_at_utc"] != captured:
            raise ValueError("evidence integrity failure")
        return snapshot

    def get(self, digest, *, identity):
        with closing(self._connect()) as db:
            row = db.execute("SELECT digest,lineage,branch,slot,captured,payload FROM snapshots WHERE digest=? AND lineage=? AND branch=? AND slot=?", (digest,) + tuple(identity)).fetchone()
            if row is None:
                raise KeyError(digest)
            return self._verify(row)

    def history(self, *, identity):
        with closing(self._connect()) as db:
            rows = db.execute("SELECT digest,lineage,branch,slot,captured,payload FROM snapshots WHERE lineage=? AND branch=? AND slot=? ORDER BY captured,digest", tuple(identity))
            return [(row[0], self._verify(row)) for row in rows]
