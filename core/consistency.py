"""Observed-state consistency checks and history transitions. Never infer events."""
from collections import defaultdict
from contracts.snapshot import normalize_snapshot, scope, sha
from guardian import has_cycle


def consistency(snapshot):
    s = normalize_snapshot(snapshot)
    live = set(s["sims"])
    parents, unions = defaultdict(set), defaultdict(set)
    findings = []
    for row in s["relations"]:
        k, a, b = row["kind"], row["a"], row["b"]
        if a not in live or b not in live:
            findings.append(dict(code="endpoint_not_observed", a=a, b=b, kind=k))
        if k == "parent":
            parents[b].add(a)
        else:
            unions[a,b].add(k)
    for child, values in sorted(parents.items()):
        if len(values) > 2:
            findings.append(dict(code="native_parent_limit_exceeded", child=child, parents=sorted(values)))
    for (a,b), states in sorted(unions.items()):
        if len(states) > 1:
            findings.append(dict(code="ambiguous_union_state", a=a,b=b,states=sorted(states)))
    if has_cycle({("parent",p,c) for c,values in parents.items() for p in values}):
        findings.append(dict(code="ancestry_cycle"))
    return dict(snapshot_sha256=sha(s), coverage=s["coverage"], findings=findings,
                mutation_eligible=False)


def transitions(previous, current):
    old, now = normalize_snapshot(previous), normalize_snapshot(current)
    if scope(old) != scope(now):
        raise ValueError("different snapshot scope")
    if old["captured_at_utc"] >= now["captured_at_utc"]:
        raise ValueError("strict chronological order required; simultaneous observations ambiguous")
    def index(s):
        return {(r["kind"],r["a"],r["b"]):r["parent_type"] for r in s["relations"]}
    before, after = index(old), index(now)
    changes = []
    for k in sorted(before.keys() | after.keys()):
        if k not in before:
            status = "new_observation" if old["coverage"] == "complete" else "newly_observed"
        elif k not in after:
            status = "not_observed" if now["coverage"] != "complete" else "absent_in_complete_capture"
        elif before[k] != after[k]:
            status = "parent_type_changed"
        else:
            continue
        changes.append(dict(kind=k[0], a=k[1], b=k[2], status=status))
    return dict(schema=1, mode="observation_delta", previous_sha256=sha(old), current_sha256=sha(now),
                from_utc=old["captured_at_utc"], to_utc=now["captured_at_utc"],
                changes=changes, events_inferred=False)
