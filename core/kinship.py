"""Observed kinship, without inferred marriages or certainty from missing data."""
from collections import defaultdict, deque
from contracts.snapshot import normalize_snapshot, scope, sha
from guardian import sim_id, has_cycle


class Kinship:
    def __init__(self, snapshot):
        self.snapshot = normalize_snapshot(snapshot)
        self.parents = defaultdict(set)
        self.children = defaultdict(set)
        self.types = {}
        self.sims = set(self.snapshot["sims"])
        edges = set()
        for row in self.snapshot["relations"]:
            k, a, b = row["kind"], row["a"], row["b"]
            if k == "parent":
                edges.add((k,a,b))
                self.parents[b].add(a)
                self.children[a].add(b)
                self.types[a,b] = row["parent_type"]
        if has_cycle(edges):
            raise ValueError("cyclic observed ancestry")

    def _walk(self, start, adjacency):
        distances = {}
        q = deque([(start,0)])
        while q:
            node, depth = q.popleft()
            for other in sorted(adjacency.get(node, ())):
                if other not in distances:
                    distances[other] = depth+1
                    q.append((other,depth+1))
        return dict(sorted(distances.items()))

    def profile(self, sim):
        sim = sim_id(sim)
        if sim not in self.sims:
            raise KeyError(sim)
        parents = self.parents.get(sim,set())
        siblings = set()
        for p in parents:
            siblings.update(self.children[p])
        siblings.discard(sim)
        relationships = []
        for sibling in sorted(siblings):
            other = self.parents[sibling]
            common = parents & other
            if len(parents)==len(other)==2 and parents==other:
                classification = "two_shared_parents"
            elif len(parents)==len(other)==2 and len(common)==1:
                classification = "one_shared_parent_two_observed_each"
            else:
                classification = "shared_parent_incomplete_or_extended"
            relationships.append(dict(sim_id=sibling,classification=classification,shared_parents=sorted(common)))
        return dict(sim_id=sim,coverage=self.snapshot["coverage"],
            parents=[dict(sim_id=p,parent_type=self.types[p,sim],present=p in self.sims) for p in sorted(parents)],
            children=sorted(self.children.get(sim,())),siblings=relationships,
            ancestors=self._walk(sim,self.parents),descendants=self._walk(sim,self.children))


def diagnose(previous, current):
    old, now = normalize_snapshot(previous), normalize_snapshot(current)
    if scope(old) != scope(now):
        raise ValueError("different snapshot scope")
    if old["captured_at_utc"] > now["captured_at_utc"]:
        raise ValueError("historical observation later than current")
    live = set(now["sims"])
    previous_rows = {(r["kind"],r["a"],r["b"]):r for r in old["relations"]}
    current_rows = {(r["kind"],r["a"],r["b"]):r for r in now["relations"]}
    findings = []
    for key in sorted(previous_rows.keys()-current_rows.keys()):
        k,a,b=key
        if now["coverage"] != "complete":
            status="unknown_coverage"
        elif a not in live or b not in live:
            status="archive_only"
        elif k=="parent":
            status="review_parent_missing"
        else:
            status="review_union_changed"
        findings.append(dict(kind=k,a=a,b=b,status=status))
    for key in sorted(previous_rows.keys() & current_rows.keys()):
        if previous_rows[key]["parent_type"] != current_rows[key]["parent_type"]:
            k,a,b=key
            findings.append(dict(kind=k,a=a,b=b,status="review_parent_type_changed"))
    return dict(mode="read_only",previous_sha256=sha(old),current_sha256=sha(now),findings=findings,repair_allowed=False)
