"""Versioned local evidence vault. Append-only; never accesses game saves."""
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from contracts.snapshot import normalize_snapshot, canonical, sha, decode, scope, token, MAX_BYTES
from core.consistency import transitions

VERSION = 2
MAX_BATCH = 1024
DEFAULT_SCOPE_BYTES = 256 * 1024 * 1024
DEFAULT_SCOPE_ROWS = 100000
_COLUMNS = "digest,lineage,branch,slot,captured,payload"
_EVENT_COLUMNS = "digest,lineage,branch,slot,previous_digest,current_digest,payload"


class QuotaExceeded(ValueError):
    """No data was discarded or partially inserted."""


def _identity(value):
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise ValueError("expected lineage, branch, slot")
    return tuple(token(v) for v in value)


def _positive(value):
    if type(value) is not int or value < 1:
        raise ValueError("quota must be a positive integer")
    return value


class Vault:
    def __init__(self, path, *, max_scope_bytes=DEFAULT_SCOPE_BYTES,
                 max_scope_rows=DEFAULT_SCOPE_ROWS):
        self.path = str(Path(path).absolute())
        self.max_scope_bytes = _positive(max_scope_bytes)
        self.max_scope_rows = _positive(max_scope_rows)
        with closing(self._connect(create=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if version == 0:
                if tables not in (set(), {"snapshots"}):
                    raise ValueError("unrecognized legacy vault")
                if tables:
                    self._check_columns(db, "snapshots", _COLUMNS)
                else:
                    db.execute("CREATE TABLE snapshots (digest TEXT PRIMARY KEY, lineage TEXT NOT NULL, branch TEXT NOT NULL, slot TEXT NOT NULL, captured TEXT NOT NULL, payload BLOB NOT NULL)")
                db.execute("CREATE INDEX IF NOT EXISTS snapshot_scope ON snapshots(lineage, branch, slot, captured, digest)")
                db.execute("CREATE TABLE observation_events (digest TEXT PRIMARY KEY, lineage TEXT NOT NULL, branch TEXT NOT NULL, slot TEXT NOT NULL, previous_digest TEXT NOT NULL REFERENCES snapshots(digest), current_digest TEXT NOT NULL REFERENCES snapshots(digest), payload BLOB NOT NULL)")
                db.execute("CREATE INDEX observation_scope ON observation_events(lineage, branch, slot, current_digest,digest)")
                db.execute("PRAGMA user_version=2")
            elif version != VERSION:
                raise ValueError("unsupported vault schema version")
            self._check_columns(db, "snapshots", _COLUMNS)
            self._check_columns(db, "observation_events", _EVENT_COLUMNS)

    @staticmethod
    def _check_columns(db, table, columns):
        # Names below are internal constants, not user input.
        if [r[1] for r in db.execute("PRAGMA table_info(" + table + ")")] != columns.split(","):
            raise ValueError("vault schema mismatch: " + table)

    def _connect(self, create=False):
        mode = "rwc" if create else "rw"
        db = sqlite3.connect(Path(self.path).as_uri() + "?mode=" + mode, uri=True, timeout=5)
        try:
            db.execute("PRAGMA busy_timeout=5000")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA foreign_keys=ON")
            return db
        except BaseException:
            db.close()
            raise

    @staticmethod
    def _verify(row):
        digest, lineage, branch, slot, captured, raw = row
        snapshot = normalize_snapshot(decode(raw))
        if sha(snapshot) != digest or canonical(snapshot) != raw or scope(snapshot) != (lineage, branch, slot) or snapshot["captured_at_utc"] != captured:
            raise ValueError("evidence integrity failure")
        return snapshot

    def _usage(self, db, identity):
        totals = [db.execute("SELECT COUNT(*),COALESCE(SUM(length(payload)),0) FROM " + table +
                             " WHERE lineage=? AND branch=? AND slot=?", identity).fetchone()
                  for table in ("snapshots", "observation_events")]
        return [sum(x[i] for x in totals) for i in (0, 1)]

    def _charge(self, usage, size):
        if usage[0] + 1 > self.max_scope_rows or usage[1] + size > self.max_scope_bytes:
            raise QuotaExceeded("scope quota exceeded; export or increase quota, no automatic deletion")
        usage[0] += 1
        usage[1] += size

    def _insert_snapshots(self, db, snapshots, identity, usage):
        if not isinstance(snapshots, (list, tuple)) or len(snapshots) > MAX_BATCH:
            raise ValueError("invalid batch; import at most 1024 snapshots per transaction")
        digests = []
        total = 0
        for snapshot in snapshots:
            value = normalize_snapshot(snapshot)
            if scope(value) != identity:
                raise ValueError("snapshot scope mismatch")
            digest, raw = sha(value), canonical(value)
            total += len(raw)
            if total > MAX_BYTES:
                raise ValueError("batch byte budget exceeded")
            existing = db.execute("SELECT " + _COLUMNS + " FROM snapshots WHERE digest=?", (digest,)).fetchone()
            if existing is not None:
                if self._verify(existing) != value:
                    raise ValueError("stored evidence differs from digest")
            else:
                self._charge(usage, len(raw))
                db.execute("INSERT INTO snapshots VALUES (?,?,?,?,?,?)", (digest,) + identity + (value["captured_at_utc"], raw))
            digests.append(digest)
        return digests

    def append(self, snapshot):
        value = normalize_snapshot(snapshot)
        return self.import_history([value], identity=scope(value))[0]

    def import_history(self, snapshots, *, identity):
        """Atomic scoped batch; duplicate snapshots converge, branches never merge."""
        identity = _identity(identity)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            return self._insert_snapshots(db, snapshots, identity, self._usage(db, identity))

    def _get(self, db, digest, identity):
        row = db.execute("SELECT " + _COLUMNS + " FROM snapshots WHERE digest=? AND lineage=? AND branch=? AND slot=?", (digest,) + identity).fetchone()
        if row is None:
            raise KeyError(digest)
        return self._verify(row)

    def get(self, digest, *, identity):
        with closing(self._connect()) as db:
            return self._get(db, digest, _identity(identity))

    def _history(self, db, identity):
        rows = db.execute("SELECT " + _COLUMNS + " FROM snapshots WHERE lineage=? AND branch=? AND slot=? ORDER BY captured,digest", identity)
        return [(row[0], self._verify(row)) for row in rows]

    def history(self, *, identity):
        with closing(self._connect()) as db:
            return self._history(db, _identity(identity))

    def _event(self, db, previous, current, identity):
        old = self._get(db, previous, identity)
        now = self._get(db, current, identity)
        if (old["game_build"], old["adapter_id"]) != (now["game_build"], now["adapter_id"]):
            raise ValueError("cross-build/adapter observation delta refused")
        return transitions(old, now)

    def _insert_event(self, db, previous, current, identity, usage):
        event = self._event(db, previous, current, identity)
        digest, raw = sha(event), canonical(event)
        if len(raw) > MAX_BYTES:
            raise ValueError("observation delta byte budget exceeded")
        row = db.execute("SELECT "+_EVENT_COLUMNS+" FROM observation_events WHERE digest=?", (digest,)).fetchone()
        expected = (digest,) + identity + (previous, current, raw)
        if row is not None:
            if row != expected:
                raise ValueError("observation event integrity failure")
        else:
            self._charge(usage, len(raw))
            db.execute("INSERT INTO observation_events VALUES (?,?,?,?,?,?,?)", expected)
        return digest

    def record_transition(self, previous, current, *, identity):
        """Persist a derived observation delta, never infer a game hook event."""
        identity = _identity(identity)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            return self._insert_event(db, previous, current, identity, self._usage(db, identity))

    def _events(self, db, identity):
        rows = db.execute("SELECT "+_EVENT_COLUMNS+" FROM observation_events WHERE lineage=? AND branch=? AND slot=? ORDER BY digest", identity)
        events = []
        for digest, lineage, branch, slot, previous, current, raw in rows:
            event = self._event(db, previous, current, (lineage, branch, slot))
            if sha(event) != digest or canonical(event) != raw:
                raise ValueError("observation event integrity failure")
            events.append((digest, event))
        return sorted(events, key=lambda item: (item[1]["to_utc"], item[1]["from_utc"], item[0]))

    def events(self, *, identity):
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            return self._events(db, _identity(identity))

    def audit(self, *, identity):
        """Verify database structure plus every snapshot/delta in the named scope."""
        identity = _identity(identity)
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite integrity check failed")
            if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ValueError("dangling event reference")
            history = self._history(db, identity)
            events = self._events(db, identity)
            return dict(snapshots=len(history), events=len(events), integrity="verified")

    def export_scope(self, *, identity):
        """Bounded canonical archive; no pruning or game access."""
        identity = _identity(identity)
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            count, size = self._usage(db, identity)
            if count > MAX_BATCH or size > MAX_BYTES:
                raise ValueError("scope exceeds portable archive budget; no truncation")
            body = dict(schema=1, identity=list(identity),
                        snapshots=[s for _, s in self._history(db, identity)],
                        events=[{"digest": d, "previous": e["previous_sha256"], "current": e["current_sha256"]}
                                for d, e in self._events(db, identity)])
            raw = canonical(dict(body=body, sha256=sha(body)))
            if len(raw) > MAX_BYTES:
                raise ValueError("archive exceeds byte budget; no truncation")
            return raw

    def restore_scope(self, raw, *, identity):
        """Verify canonical archive, then append atomically. Never overwrite evidence."""
        identity = _identity(identity)
        envelope = decode(raw)
        if not isinstance(envelope, dict) or set(envelope) != {"body", "sha256"}:
            raise ValueError("invalid evidence archive envelope")
        body = envelope["body"]
        if not isinstance(body, dict) or set(body) != {"schema", "identity", "snapshots", "events"}:
            raise ValueError("invalid evidence archive body")
        if type(body["schema"]) is not int or body["schema"] != 1 or _identity(body["identity"]) != identity:
            raise ValueError("archive schema/scope mismatch")
        if sha(body) != envelope["sha256"] or canonical(envelope) != raw:
            raise ValueError("archive checksum/canonicalization mismatch")
        if not isinstance(body["snapshots"], list) or not isinstance(body["events"], list) or len(body["snapshots"]) + len(body["events"]) > MAX_BATCH:
            raise ValueError("archive budget exceeded")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            usage = self._usage(db, identity)
            digests = set(self._insert_snapshots(db, body["snapshots"], identity, usage))
            for event in body["events"]:
                if not isinstance(event, dict) or set(event) != {"digest", "previous", "current"} or not all(isinstance(v, str) for v in event.values()):
                    raise ValueError("invalid event record")
                if event["previous"] not in digests or event["current"] not in digests:
                    raise ValueError("archive event lacks internal evidence")
                if self._insert_event(db, event["previous"], event["current"], identity, usage) != event["digest"]:
                    raise ValueError("archive event digest mismatch")
            return dict(snapshots=len(digests), events=len(body["events"]))


    def backup_to(self, destination):
        """Consistent full-vault SQLite backup; publish only after verification.
        Existing destinations are never overwritten. No restore over live DB.
        """
        target = Path(destination).absolute()
        if target.exists() or target.is_symlink():
            raise FileExistsError(str(target))
        fd, staging = tempfile.mkstemp(prefix=".vault-backup-", suffix=".db", dir=str(target.parent))
        os.close(fd)
        try:
            with closing(self._connect()) as src, closing(sqlite3.connect(staging)) as dst:
                src.backup(dst)
            verified = Vault(staging, max_scope_bytes=self.max_scope_bytes,
                             max_scope_rows=self.max_scope_rows)
            result = verified.audit_all()
            with open(staging, "rb") as handle:
                os.fsync(handle.fileno())
            # Atomic no-clobber publication in the same directory.
            # If the filesystem doesn't support hardlinks, fail; never overwrite.
            os.link(staging, str(target))
            return result
        finally:
            os.unlink(staging)

    def audit_all(self):
        """Verify every scope, including evidence that has no requested scope."""
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite integrity check failed")
            if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ValueError("dangling event reference")
            identities = db.execute("SELECT lineage,branch,slot FROM snapshots UNION SELECT lineage,branch,slot FROM observation_events").fetchall()
            snapshots, events = 0, 0
            for identity in identities:
                identity = _identity(identity)
                snapshots += len(self._history(db, identity))
                events += len(self._events(db, identity))
            return dict(scopes=len(identities), snapshots=snapshots, events=events, integrity="verified")
