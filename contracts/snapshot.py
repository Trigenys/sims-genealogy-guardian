"""Shared read-only snapshot v2: no native writes, no implicit identity migration."""
import hashlib
import json
from datetime import datetime
import re
from guardian import sim_id

IDENTITY = re.compile(r"[!-~]{1,256}")
HASH = re.compile(r"[0-9a-f]{64}")
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
UNIONS = {"married", "divorced", "widowed"}
PARENT_TYPES = {"biological", "adoptive", "unknown"}
MAX_BYTES = 64 * 1024 * 1024


def exact(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError("unexpected or missing fields")


def token(value):
    if not isinstance(value, str) or not IDENTITY.fullmatch(value):
        raise ValueError("invalid ASCII identity")
    return value


def stamp(value):
    if not isinstance(value, str) or not STAMP.fullmatch(value):
        raise ValueError("expected UTC timestamp")
    datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    return value


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def decode(raw):
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        raise ValueError("invalid byte budget")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("utf-8")


def sha(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def normalize_snapshot(data):
    exact(data, ("schema", "lineage_id", "branch_id", "slot_id", "game_build", "adapter_id", "captured_at_utc", "coverage", "sims", "relations"))
    if type(data["schema"]) is not int or data["schema"] != 2:
        raise ValueError("unsupported schema")
    out = {k: token(data[k]) for k in ("lineage_id", "branch_id", "slot_id", "game_build", "adapter_id")}
    out.update(schema=2, captured_at_utc=stamp(data["captured_at_utc"]))
    if data["coverage"] not in ("complete", "partial", "unknown"):
        raise ValueError("invalid coverage")
    out["coverage"] = data["coverage"]
    if not isinstance(data["sims"], list) or not isinstance(data["relations"], list):
        raise ValueError("expected lists")
    sims = {sim_id(v) for v in data["sims"]}
    rows = {}
    for row in data["relations"]:
        exact(row, ("kind", "a", "b", "parent_type"))
        a, b = sim_id(row["a"]), sim_id(row["b"])
        kind, parent_type = row["kind"], row["parent_type"]
        if a == b:
            raise ValueError("self relationship")
        if kind == "parent":
            if not isinstance(parent_type, str) or parent_type not in PARENT_TYPES:
                raise ValueError("invalid parent type")
        elif isinstance(kind, str) and kind in UNIONS:
            if parent_type is not None:
                raise ValueError("union cannot have parent type")
            a, b = sorted((a, b))
        else:
            raise ValueError("unknown relation kind")
        key = kind, a, b
        if key in rows and rows[key]["parent_type"] != parent_type:
            raise ValueError("conflicting parent types")
        rows[key] = dict(kind=kind, a=a, b=b, parent_type=parent_type)
    out.update(sims=sorted(sims), relations=[rows[k] for k in sorted(rows)])
    return out


def scope(snapshot):
    return tuple(snapshot[k] for k in ("lineage_id", "branch_id", "slot_id"))


def migrate_v1(data, *, lineage_id, branch_id, slot_id, game_build, adapter_id, captured_at_utc):
    from guardian import normalize
    old = normalize(data)
    if old["lineage"] != lineage_id:
        raise ValueError("explicit matching legacy lineage required")
    return normalize_snapshot(dict(schema=2, lineage_id=lineage_id, branch_id=branch_id,
        slot_id=slot_id, game_build=game_build, adapter_id=adapter_id, captured_at_utc=captured_at_utc,
        coverage="unknown", sims=old["sims"], relations=[dict(r, parent_type="unknown" if r["kind"] == "parent" else None) for r in old["relations"]]))


def evidence_ref(snapshot, kind, a, b):
    """Content-addressed historical observation; not authorization."""
    s = normalize_snapshot(snapshot)
    a, b = sim_id(a), sim_id(b)
    if kind in UNIONS:
        a, b = sorted((a, b))
    matches = [r for r in s["relations"] if (r["kind"], r["a"], r["b"]) == (kind, a, b)]
    if not matches:
        raise ValueError("relationship absent from evidence")
    return dict(schema=1, snapshot_sha256=sha(s), lineage_id=s["lineage_id"], branch_id=s["branch_id"],
                slot_id=s["slot_id"], captured_at_utc=s["captured_at_utc"], relation=matches[0])
