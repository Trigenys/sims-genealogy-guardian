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
        return self.import_history([value], identity=scope(value))[0]

    def import_history(self, snapshots, *, identity):
        """One scoped atomic batch; duplicate snapshots converge, branches never merge."""
        if not isinstance(snapshots, (list, tuple)) or len(snapshots) > 1024:
            raise ValueError("invalid batch; import at most 1024 snapshots per transaction")
        identity = tuple(identity)
        digests = []
        total = 0
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for snapshot in snapshots:
                value = normalize_snapshot(snapshot)
                if scope(value) != identity:
                    raise ValueError("snapshot scope mismatch")
                digest, raw = sha(value), canonical(value)
                total += len(raw)
                if total > 64 * 1024 * 1024:
                    raise ValueError("batch byte budget exceeded")
                existing = db.execute("SELECT digest,lineage,branch,slot,captured,payload FROM snapshots WHERE digest=?", (digest,)).fetchone()
                if existing is not None:
                    if self._verify(existing) != value:
                        raise ValueError("stored evidence differs from digest")
                else:
                    db.execute("INSERT INTO snapshots VALUES (?,?,?,?,?,?)", (digest,) + scope(value) + (value["captured_at_utc"], raw))
                digests.append(digest)
        return digests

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
