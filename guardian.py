"""Read-only evidence comparison for one save lineage. No game API writes."""
import argparse
import hashlib
import json
from collections import defaultdict, deque
from pathlib import Path

KINDS = {'parent', 'married', 'divorced', 'widowed'}
MAX_BYTES = 64 * 1024 * 1024


def load(path):
    with Path(path).open('rb') as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('snapshot exceeds input byte budget; no truncation')
    return normalize(json.loads(raw))


def sim_id(v):
    if not isinstance(v, str) or not v.isascii() or not v.isdecimal() or len(v) > 20 or not 0 < int(v) < 2**64 or str(int(v)) != v:
        raise ValueError('Sim ID must be canonical positive uint64 decimal string')
    return v


def normalize(data):
    if not isinstance(data, dict) or type(data.get('schema')) is not int or data['schema'] != 1:
        raise ValueError('unsupported snapshot schema')
    lineage = data.get('lineage')
    if not isinstance(lineage, str) or not lineage.strip():
        raise ValueError('explicit save lineage required')
    if not isinstance(data.get('sims'), list) or not isinstance(data.get('relations'), list):
        raise ValueError('missing sims or relations')
    sims = {sim_id(value) for value in data['sims']}
    result = set()
    for row in data['relations']:
        if not isinstance(row, dict) or row.get('kind') not in KINDS:
            raise ValueError('unknown relation')
        kind, a, b = row['kind'], sim_id(row.get('a')), sim_id(row.get('b'))
        if a == b:
            raise ValueError('self relationship')
        if kind != 'parent':
            a, b = sorted((a, b))
        result.add((kind, a, b))
    return {'schema': 1, 'lineage': lineage, 'sims': sorted(sims),
            'relations': [dict(kind=k, a=a, b=b) for k, a, b in sorted(result)]}


def digest(snapshot):
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def edges(snapshot):
    return {(r['kind'], r['a'], r['b']) for r in snapshot['relations']}


def has_cycle(relations):
    children, indegree = defaultdict(set), defaultdict(int)
    for k, a, b in relations:
        if k != 'parent':
            continue
        indegree.setdefault(a, 0)
        if b not in children[a]:
            children[a].add(b)
            indegree[b] += 1
    queue = deque(n for n, d in indegree.items() if not d)
    seen = 0
    while queue:
        a = queue.popleft()
        seen += 1
        for b in children[a]:
            indegree[b] -= 1
            if not indegree[b]:
                queue.append(b)
    return seen != len(indegree)


def compare(previous, current):
    old, now = normalize(previous), normalize(current)
    if old['lineage'] != now['lineage']:
        raise ValueError('different save lineages; comparison refused')
    before, after = edges(old), edges(now)
    live, historical = set(now['sims']), set(old['sims'])
    issues = []
    def add(code, edge, status):
        k, a, b = edge
        issues.append(dict(code=code, kind=k, a=a, b=b, status=status))
    for edge in sorted(after):
        k, a, b = edge
        if a not in live or b not in live:
            add('endpoint_not_in_snapshot', edge, 'review')
        if k == 'married' and ({('divorced', a, b), ('widowed', a, b)} & after):
            add('inconsistent_union_state', edge, 'review')
    for edge in sorted(before - after):
        k, a, b = edge
        if a not in live or b not in live:
            add('historical_endpoint_missing', edge, 'archive_only')
        elif k == 'parent':
            add('historical_parent_missing', edge, 'review')
        else:
            add('historical_union_changed', edge, 'review')
    return dict(schema=1, mode='read_only', lineage=now['lineage'],
                previous_sha256=digest(old), current_sha256=digest(now),
                missing_sim_ids=sorted(historical - live), issues=issues,
                ancestry_cycle_current=has_cycle(after),
                ancestry_cycle_if_all_historical_parents_restored=has_cycle(after | before),
                repair_allowed=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('previous')
    p.add_argument('current')
    args = p.parse_args()
    print(json.dumps(compare(load(args.previous), load(args.current)), indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
