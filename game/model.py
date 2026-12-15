"""Capture records produced by the read adapters (issues #15, #16, #18).

The capture document is this package's own output. Its projection to the core
snapshot (guardian.py schema 1) is provisional: the canonical game projection
and the evidence format are still open in issue #12, owned by the core.
"""
import hashlib
import json
import re

CAPTURE_KIND = 'genealogy-guardian/game-capture'
CAPTURE_SCHEMA = 1
UNION_STATES = ('married', 'divorced', 'widowed')
_OPAQUE_RE = re.compile(r'^[!-~]{1,256}$')
_UTC_RE = re.compile(r'^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$')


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
    if not isinstance(value, str) or not _OPAQUE_RE.match(value):
        raise ValueError('%s must be 1 to 256 printable ASCII chars without spaces' % name)
    return value


def utc_timestamp(value):
    if not isinstance(value, str) or not _UTC_RE.match(value):
        raise ValueError('timestamp must be UTC like 2026-12-15T20:00:00Z')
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

    def __hash__(self):
        return hash(self.key())


class Observation(object):
    """What one adapter read. Mutable while an adapter fills it, then frozen."""

    def __init__(self):
        self.sims = set()
        self.parents = set()          # (parent_id, child_id)
        self.unions = {}              # (a, b) sorted -> state
        self.anomalies = []
        self.unmapped_bits = set()
        self.complete = True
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


class Capture(object):
    """One read-only capture of one slot, with provenance."""

    def __init__(self, context, report, observation, captured_at_utc, source_notes=()):
        self.context = context
        self.report = report
        self.observation = observation
        self.captured_at_utc = utc_timestamp(captured_at_utc)
        self.source_notes = tuple(source_notes)

    def to_dict(self):
        obs = self.observation
        return dict(
            kind=CAPTURE_KIND, schema=CAPTURE_SCHEMA,
            context=self.context.to_dict(),
            game_build=self.report.build, build_family=self.report.family,
            adapter_id=self.report.adapter_id, mode=self.report.mode,
            qualified=self.report.qualified, write_allowed=False,
            captured_at_utc=self.captured_at_utc, complete=obs.complete,
            sims=sorted(obs.sims, key=int),
            parents=[dict(parent=p, child=c) for p, c in sorted(obs.parents, key=lambda e: (int(e[0]), int(e[1])))],
            unions=[dict(a=a, b=b, state=s) for (a, b), s in sorted(obs.unions.items(), key=lambda i: (int(i[0][0]), int(i[0][1])))],
            unmapped_relationship_bits=sorted(obs.unmapped_bits),
            anomalies=list(obs.anomalies),
            source_notes=list(self.source_notes),
        )

    def sha256(self):
        return sha256_of(self.to_dict())

    def to_core_snapshot(self):
        """Provisional projection to guardian.py schema 1 (pending #12).

        The lineage given to the core is the full lineage/branch/slot triple so
        that two branches or slots are never compared as one lineage.
        """
        obs = self.observation
        relations = [dict(kind='parent', a=p, b=c) for p, c in sorted(obs.parents)]
        relations += [dict(kind=s, a=a, b=b) for (a, b), s in sorted(obs.unions.items())]
        lineage = '/'.join(self.context.key())
        return dict(schema=1, lineage=lineage, sims=sorted(obs.sims), relations=relations)
