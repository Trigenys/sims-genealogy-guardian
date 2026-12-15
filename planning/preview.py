"""Conservative repair candidates. Not an executable repair plan or consent."""
from collections import defaultdict
from contracts.snapshot import normalize_snapshot, scope, sha, evidence_ref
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
    counts = defaultdict(int)
    for a,b in parents:
        counts[b] += 1
    candidates, deferred = [], []
    for child, values in sorted(by_child.items()):
        for a, kind in values:
            reasons = list(blocked)
            if a not in live or child not in live:
                reasons.append("endpoint_missing")
            if kind == "unknown":
                reasons.append("parent_type_unknown")
            if counts[child] + len(values) > 2:
                reasons.append("parent_limit_or_competing_candidates")
            # Refuse even a legitimate historical replacement if current parents differ.
            if any(b == child and (p,b) not in old_parents for p,b in parents):
                reasons.append("current_parent_differs")
            if any(b == child and old_parents.get((p,b)) != t for (p,b),t in parents.items()):
                reasons.append("current_parent_type_differs")
            item = dict(kind="parent_candidate",a=a,b=child,parent_type=kind,
                        evidence=evidence_ref(old,"parent",a,child))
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
                historical_snapshot_sha256=sha(old), candidates=candidates,
                deferred=deferred, blocking_reasons=blocked,
                executable=False, authorization_required=True,
                union_changes_proposed=False)
