"""Pure plan simulation: this module cannot read or mutate game files.

Candidate baseline and plan wire are for cross-review; neither is a native
projection or an authorization. The runtime owner must qualify #12 first.
"""
from collections import defaultdict
from uuid import UUID, uuid5

from contracts.snapshot import normalize_snapshot, sha, exact, HASH, UNIONS
from core.consistency import consistency
from guardian import sim_id, has_cycle
from planning.preview import preview

_NAMESPACE = UUID("d2091825-5975-4fc4-9f44-1bbbf76bc0c0")
_MAX_OPERATIONS = 1024


def _uuid(value):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError("expected canonical UUID")
    return value


def candidate_baseline(snapshot):
    """Candidate state digest, excluding capture time; not a qualified projection."""
    value = normalize_snapshot(snapshot)
    del value["captured_at_utc"]
    return sha(value)


def simulate(snapshot, operations):
    """Validate sequential preconditions and graph invariants, no writes.
    Evidence verification and authorization are separate mandatory gates.
    """
    s = normalize_snapshot(snapshot)
    if s["coverage"] != "complete" or consistency(s)["findings"]:
        raise ValueError("incomplete or inconsistent source")
    if not isinstance(operations, list) or not 1 <= len(operations) <= _MAX_OPERATIONS:
        raise ValueError("invalid operation count")
    live = set(s["sims"])
    parents = {(r["a"],r["b"]) for r in s["relations"] if r["kind"]=="parent"}
    unions = {(r["a"],r["b"]):r["kind"] for r in s["relations"] if r["kind"] in UNIONS}
    counts = defaultdict(int)
    for a,b in parents:
        counts[b] += 1
    seen = set()
    for op in operations:
        exact(op, ("op_id","kind","a","b","before","after","evidence_refs","intent"))
        op_id = _uuid(op["op_id"])
        if op_id in seen:
            raise ValueError("duplicate operation id")
        seen.add(op_id)
        kind, a, b = op["kind"], sim_id(op["a"]), sim_id(op["b"])
        if a == b or a not in live or b not in live:
            raise ValueError("invalid operation endpoints")
        refs = op["evidence_refs"]
        if not isinstance(refs,list) or not refs or not all(isinstance(x,str) and HASH.fullmatch(x) for x in refs) or len(refs)!=len(set(refs)):
            raise ValueError("invalid evidence references")
        if op["intent"] not in ("restore","manual_edit"):
            raise ValueError("invalid intent")
        before,after = op["before"],op["after"]
        if kind in ("add_parent","remove_parent"):
            if type(before) is not bool or type(after) is not bool or before == after:
                raise ValueError("invalid parent transition")
            if before != ((a,b) in parents) or after != (kind=="add_parent"):
                raise ValueError("parent precondition failed")
            if after:
                parents.add((a,b))
                counts[b] += 1
                if counts[b] > 2:
                    raise ValueError("intermediate parent limit exceeded")
            else:
                parents.remove((a,b))
                counts[b] -= 1
        elif kind == "set_union_state":
            if (a,b) != tuple(sorted((a,b))) or before not in ("none","married","divorced","widowed") or after not in ("none","married","divorced","widowed") or before == after:
                raise ValueError("invalid union transition")
            if unions.get((a,b),"none") != before:
                raise ValueError("union precondition failed")
            if op["intent"] != "manual_edit":
                raise ValueError("union changes require explicit manual intent")
            if after == "none":
                unions.pop((a,b),None)
            else:
                unions[a,b] = after
        else:
            raise ValueError("unsupported operation kind")
        if has_cycle({("parent",p,c) for p,c in parents}):
            raise ValueError("intermediate ancestry cycle")
    return dict(parents=[list(x) for x in sorted(parents)],
                unions=[dict(a=a,b=b,state=k) for (a,b),k in sorted(unions.items())],
                simulated=True, executable=False)


def review_draft(previous,current):
    """Immutable content-addressed proposal from verified-shape observations.
    Draft wire is NOT an executable or accepted plan; it must be recomputed
    using evidence retrieved/verified by the runtime and qualified projection.
    """
    old,now = normalize_snapshot(previous),normalize_snapshot(current)
    candidates = preview(old,now)
    if not candidates["candidates"]:
        return dict(mode="review_only", executable=False, plan_candidate=None, preview=candidates)
    manifest = {sha(item["evidence"]):item["evidence"] for item in candidates["candidates"]}
    baseline, evidence = candidate_baseline(now),sha(manifest)
    ops=[]
    for item in candidates["candidates"]:
        ref=sha(item["evidence"])
        op=dict(kind="add_parent",a=item["a"],b=item["b"],before=False,after=True,
                evidence_refs=[ref],intent="restore")
        op["op_id"]=str(uuid5(_NAMESPACE,baseline+":"+sha(op)))
        ops.append(op)
    plan=dict(schema=1,lineage_id=now["lineage_id"],branch_id=now["branch_id"],slot_id=now["slot_id"],
              game_build=now["game_build"],adapter_id=now["adapter_id"],baseline_sha256=baseline,
              evidence_sha256=evidence,operations=ops)
    plan["plan_id"]=str(uuid5(_NAMESPACE,sha(plan)))
    simulated=simulate(now,ops)
    return dict(mode="review_only",executable=False,authorization_required=True,
                native_projection_qualified=False,plan_candidate=plan,
                candidate_sha256=sha(plan),evidence_manifest=manifest,
                preview=candidates,simulation=simulated)


def verify_draft(draft, previous, current):
    """Recompute from input snapshots; refuses changed draft, scope or evidence.
    No receipt handling or authorization claim.
    """
    expected = review_draft(previous,current)
    if not expected.get("plan_candidate") or sha(draft) != sha(expected):
        raise ValueError("draft no longer matches the observations")
    return expected["candidate_sha256"]
