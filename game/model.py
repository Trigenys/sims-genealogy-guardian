"""Capture records produced by the read adapters (issues #15, #16, #18, #19).

Two outputs, kept separate:
- the raw capture document (to_dict / sha256): everything the adapter saw,
  including anomalies and native provenance;
- the shared read-only snapshot v2 (to_snapshot_v2), defined by the core in
  contracts/snapshot.py and docs/snapshot-contract.md (#12). Lineage, branch
  and slot stay separate fields there; nothing is concatenated.
"""
import hashlib
import json
import re
from datetime import datetime

CAPTURE_KIND = 'genealogy-guardian/game-capture'
CAPTURE_SCHEMA = 2
UNION_STATES = ('married', 'divorced', 'widowed')
_OPAQUE_RE = re.compile(r'[!-~]{1,256}')
_UTC_RE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z')

# Anomalies meaning that some data could not be read, so absence is not evidence.
COVERAGE_GAPS = frozenset(['read_error', 'invalid_sim_id', 'invalid_relationship_bit'])


class ArchiveOnly(ValueError):
    """The source has no trustworthy capture date: keep it as archive, no chronology."""


def sim_id(value):
    """Canonical positive uint64 as a decimal string (same rule as the core)."""
    if isinstance(value, bool):
        raise ValueError('Sim ID must not be a boolean')
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and value.isdigit() and value.isascii() and len(value) <= 20:
        number = int(value)
        if str(number) != value:
            raise ValueError('Sim ID must not have leading zeros')
    else:
        raise ValueError('Sim ID must be an int or a decimal string')
    if not 0 < number < 2 ** 64:
        raise ValueError('Sim ID must be a positive uint64')
    return str(number)


def opaque_id(value, name):
    if not isinstance(value, str) or not _OPAQUE_RE.fullmatch(value):
        raise ValueError('%s must be 1 to 256 printable ASCII chars without spaces' % name)
    return value


def utc_timestamp(value):
    """UTC seconds like 2026-12-15T20:00:00Z, and a real calendar date."""
    if not isinstance(value, str) or not _UTC_RE.fullmatch(value):
        raise ValueError('timestamp must be UTC like 2026-12-15T20:00:00Z')
    datetime.strptime(value, '%Y-%m-%dT%H:%M:%SZ')
    return value


def canonical_bytes(document):
    """Canonical JSON aligned with docs/repair-contract.md (v1 canonicalisation)."""
    return json.dumps(document, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=True, allow_nan=False).encode('ascii')


def sha256_of(document):
    return hashlib.sha256(canonical_bytes(document)).hexdigest()


def union_key(a, b):
    a, b = sim_id(a), sim_id(b)
    if a == b:
        raise ValueError('a union needs two distinct Sims')
    return tuple(sorted((a, b)))


def _by_int(values):
    return sorted(values, key=lambda v: tuple(int(x) for x in v) if isinstance(v, tuple) else int(v))


class CaptureContext(object):
    """Where a capture comes from. Lineage, branch and slot stay separate (R3)."""

    __slots__ = ('lineage_id', 'branch_id', 'slot_id')

    def __init__(self, lineage_id, branch_id, slot_id):
        self.lineage_id = opaque_id(lineage_id, 'lineage_id')
        self.branch_id = opaque_id(branch_id, 'branch_id')
        self.slot_id = opaque_id(slot_id, 'slot_id')

    def key(self):
        return (self.lineage_id, self.branch_id, self.slot_id)

    def to_dict(self):
        return dict(lineage_id=self.lineage_id, branch_id=self.branch_id, slot_id=self.slot_id)

    def __eq__(self, other):
        return isinstance(other, CaptureContext) and self.key() == other.key()

    def __ne__(self, other):
        return not self == other

    def __hash__(self):
        return hash(self.key())


class Observation(object):
    """What one adapter read. Mutable while an adapter fills it, then frozen."""

    def __init__(self):
        self.sims = set()
        self.parents = set()          # (parent_id, child_id)
        self.unions = {}              # (a, b) sorted -> single agreed state
        self.union_conflicts = {}     # (a, b) sorted -> sorted list of disagreeing states
        self.anomalies = []
        self.unmapped_bits = set()
        self.reads_ok = True
        self._frozen = False

    def anomaly(self, code, **ids):
        if self._frozen:
            raise RuntimeError('observation is frozen')
        row = dict(code=code)
        row.update(ids)
        self.anomalies.append(row)

    def freeze(self):
        self._frozen = True
        self.anomalies.sort(key=lambda row: json.dumps(row, sort_keys=True))
        return self

    def has_coverage_gap(self):
        return not self.reads_ok or any(a['code'] in COVERAGE_GAPS for a in self.anomalies)


class Capture(object):
    """One read-only capture of one slot, with provenance.

    captured_at_utc is when the game state was observed. It may be None only
    for an offline extraction whose original capture date is unknown; such a
    capture is archive-only and never enters a chronology.
    """

    def __init__(self, context, report, observation, captured_at_utc, source_notes=(), provenance=None):
        self.context = context
        self.report = report
        self.observation = observation
        self.captured_at_utc = None if captured_at_utc is None else utc_timestamp(captured_at_utc)
        self.source_notes = tuple(source_notes)
        self.provenance = dict(provenance or {})

    @property
    def archive_only(self):
        return self.captured_at_utc is None

    @property
    def coverage(self):
        """Snapshot v2 coverage. Never 'complete' for a non-qualified source."""
        if self.observation.has_coverage_gap():
            return 'partial'
        if not self.report.qualified:
            return 'unknown'
        return 'complete'

    def to_dict(self):
        obs = self.observation
        return dict(
            kind=CAPTURE_KIND, schema=CAPTURE_SCHEMA,
            context=self.context.to_dict(),
            game_build=self.report.build, build_family=self.report.family,
            adapter_id=self.report.adapter_id, mode=self.report.mode,
            qualified=self.report.qualified, write_allowed=False,
            captured_at_utc=self.captured_at_utc, archive_only=self.archive_only,
            coverage=self.coverage, reads_ok=obs.reads_ok,
            sims=_by_int(obs.sims),
            parents=[dict(parent=p, child=c) for p, c in _by_int(obs.parents)],
            unions=[dict(a=a, b=b, state=obs.unions[(a, b)]) for a, b in _by_int(obs.unions)],
            union_conflicts=[dict(a=a, b=b, states=obs.union_conflicts[(a, b)]) for a, b in _by_int(obs.union_conflicts)],
            unmapped_relationship_bits=sorted(obs.unmapped_bits),
            anomalies=list(obs.anomalies),
            provenance=self.provenance,
            source_notes=list(self.source_notes),
        )

    def sha256(self):
        """Digest of the raw capture, kept apart from the snapshot v2 digest."""
        return sha256_of(self.to_dict())

    def snapshot_v2_input(self):
        if self.archive_only:
            raise ArchiveOnly('capture date unknown: archive only, no snapshot chronology')
        obs = self.observation
        relations = [dict(kind='parent', a=p, b=c, parent_type='unknown') for p, c in sorted(obs.parents)]
        relations += [dict(kind=s, a=a, b=b, parent_type=None) for (a, b), s in sorted(obs.unions.items())]
        # Conflicting states stay as evidence; the core flags them for review.
        for (a, b), states in sorted(obs.union_conflicts.items()):
            relations += [dict(kind=s, a=a, b=b, parent_type=None) for s in states]
        return dict(schema=2, lineage_id=self.context.lineage_id, branch_id=self.context.branch_id,
                    slot_id=self.context.slot_id, game_build=self.report.build,
                    adapter_id=self.report.adapter_id, captured_at_utc=self.captured_at_utc,
                    coverage=self.coverage, sims=sorted(obs.sims), relations=relations)

    def to_snapshot_v2(self):
        """Validated through the core's contracts.snapshot.normalize_snapshot."""
        from contracts.snapshot import normalize_snapshot
        return normalize_snapshot(self.snapshot_v2_input())
