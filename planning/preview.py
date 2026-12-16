"""Conservative repair candidates. Not an executable repair plan or consent."""
from collections import defaultdict
from contracts.snapshot import normalize_snapshot, scope, sha
from core.consistency import consistency
from guardian import has_cycle


def preview(previous, current):
    old, now = normalize_snapshot(previous), normalize_snapshot(current)
    if scope(old) != scope(now):
        raise ValueError("different snapshot scope")
    if old["captured_at_utc"] >= now["captured_at_utc"]:
        raise ValueError("strict chronological order required")
    blocked = []
    if now["coverage"] != "complete":
        blocked.append("current_capture_incomplete")
    if old["coverage"] != "complete":
        blocked.append("historical_capture_incomplete")
    if old["game_build"] != now["game_build"] or old["adapter_id"] != now["adapter_id"]:
        blocked.append("cross_adapter_or_build_unqualified")
    if consistency(now)["findings"]:
        blocked.append("current_state_inconsistent")
    if consistency(old)["findings"]:
        blocked.append("historical_state_inconsistent")
    old_parents = {(r["a"],r["b"]):r["parent_type"] for r in old["relations"] if r["kind"]=="parent"}
    parents = {(r["a"],r["b"]):r["parent_type"] for r in now["relations"] if r["kind"]=="parent"}
    live = set(now["sims"])
    by_child = defaultdict(list)
    for (a,b), kind in sorted(old_parents.items()):
        if (a,b) not in parents:
            by_child[b].append((a,kind))
    current_by_child = defaultdict(dict)
    old_digest = sha(old)
    for (a,b), kind in parents.items():
        current_by_child[b][a] = kind
    candidates, deferred = [], []
    for child, values in sorted(by_child.items()):
        for a, kind in values:
            reasons = list(blocked)
            if a not in live or child not in live:
                reasons.append("endpoint_missing")
            if kind == "unknown":
                reasons.append("parent_type_unknown")
            if len(current_by_child[child]) + len(values) > 2:
                reasons.append("parent_limit_or_competing_candidates")
            # Refuse even a legitimate historical replacement if current parents differ.
            if any((p,child) not in old_parents for p in current_by_child[child]):
                reasons.append("current_parent_differs")
            if any(old_parents.get((p,child)) != t for p,t in current_by_child[child].items()):
                reasons.append("current_parent_type_differs")
            item = dict(kind="parent_candidate",a=a,b=child,parent_type=kind,
                        evidence=dict(schema=1, snapshot_sha256=old_digest, lineage_id=old["lineage_id"],
                            branch_id=old["branch_id"], slot_id=old["slot_id"],
                            captured_at_utc=old["captured_at_utc"],
                            relation=dict(kind="parent",a=a,b=child,parent_type=kind)))
            if reasons:
                deferred.append(dict(item,reasons=sorted(set(reasons))))
            else:
                candidates.append(item)
    # Reject the entire combined candidate set if it would introduce a cycle.
    proposed = {("parent",a,b) for a,b in parents}
    proposed.update(("parent",x["a"],x["b"]) for x in candidates)
    if has_cycle(proposed):
        deferred.extend(dict(x,reasons=["combined_ancestry_cycle"]) for x in candidates)
        candidates = []
    return dict(schema=1, mode="review_only", current_snapshot_sha256=sha(now),
                historical_snapshot_sha256=old_digest, candidates=candidates,
                deferred=deferred, blocking_reasons=blocked,
                executable=False, authorization_required=True,
                union_changes_proposed=False)
