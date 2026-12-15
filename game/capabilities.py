"""Compatibility Engine and capability matrix (issue #17).

Decides, for one exact build and one set of probe results, which read adapter
may run and in which mode. Writing is never allowed by this module: there is no
write capability, no write fallback and no override switch.

Modes:
- read_qualified: the exact build is in the matrix as qualified, with evidence,
  and every capability it needs is confirmed by the probe.
- read_experimental: build not qualified, but the probe confirms the read
  surface of a candidate adapter. Output must be labelled as non-qualified.
- refuse: no adapter can read safely (unknown family without probe support,
  missing read surface, ABI not supported, or a matrix entry marked blocked).
"""
import json
import platform
import sys

from .build import LEGACY, MODERN, UNKNOWN, parse_build

# Read capabilities. There is deliberately no write capability in v1.
READ_SIM_IDS = 'read.sim_ids'
READ_GENEALOGY = 'read.genealogy_parents'
READ_RELBITS = 'read.relationship_bits'
READ_FAMILY_GRAPH = 'read.family_graph'
OBSERVE_LIFECYCLE = 'observe.lifecycle_events'

READ_CAPABILITIES = frozenset([
    READ_SIM_IDS, READ_GENEALOGY, READ_RELBITS, READ_FAMILY_GRAPH, OBSERVE_LIFECYCLE,
])

LEGACY_ADAPTER = 'legacy-read/1'
MODERN_ADAPTER = 'modern-read/1'

ADAPTER_REQUIREMENTS = {
    LEGACY_ADAPTER: frozenset([READ_SIM_IDS, READ_GENEALOGY, READ_RELBITS]),
    MODERN_ADAPTER: frozenset([READ_SIM_IDS, READ_FAMILY_GRAPH, READ_RELBITS]),
}

FAMILY_ADAPTER = {LEGACY: LEGACY_ADAPTER, MODERN: MODERN_ADAPTER}

QUALIFIED = 'qualified'
UNQUALIFIED = 'unqualified'
BLOCKED = 'blocked'
_STATUSES = frozenset([QUALIFIED, UNQUALIFIED, BLOCKED])

READ_QUALIFIED = 'read_qualified'
READ_EXPERIMENTAL = 'read_experimental'
REFUSE = 'refuse'

# The game ships CPython 3.7; bytecode for another minor version will not load.
SUPPORTED_ABI = ('CPython', (3, 7))


class MatrixEntry(object):
    __slots__ = ('build', 'adapter_id', 'status', 'capabilities', 'evidence')

    def __init__(self, build, adapter_id, status, capabilities, evidence):
        self.build = build
        self.adapter_id = adapter_id
        self.status = status
        self.capabilities = capabilities
        self.evidence = evidence


class CapabilityMatrix(object):
    """Exact-build matrix. Empty by default: no build is qualified yet."""

    def __init__(self, entries=()):
        self._entries = {}
        for entry in entries:
            if entry.build in self._entries:
                raise ValueError('duplicate matrix entry for build %s' % entry.build)
            self._entries[entry.build] = entry

    def get(self, build):
        return self._entries.get(build)

    def builds(self):
        return sorted(self._entries)

    @classmethod
    def from_json(cls, data):
        if not isinstance(data, dict) or data.get('schema') != 1 or type(data.get('schema')) is not int:
            raise ValueError('unsupported capability matrix schema')
        rows = data.get('entries')
        if not isinstance(rows, list):
            raise ValueError('matrix entries must be a list')
        entries = []
        for row in rows:
            if not isinstance(row, dict) or set(row) != {'build', 'adapter_id', 'status', 'capabilities', 'evidence'}:
                raise ValueError('matrix entry has missing or unknown fields')
            build = parse_build(row['build'])
            if build.parts is None:
                raise ValueError('matrix entry needs an exact numeric build')
            if row['adapter_id'] not in ADAPTER_REQUIREMENTS:
                raise ValueError('unknown adapter in matrix')
            if row['status'] not in _STATUSES:
                raise ValueError('unknown matrix status')
            caps = row['capabilities']
            if not isinstance(caps, list) or not all(isinstance(c, str) for c in caps):
                raise ValueError('capabilities must be a list of strings')
            unknown = set(caps) - READ_CAPABILITIES
            if unknown:
                # Includes any attempt to declare a write capability.
                raise ValueError('unknown or forbidden capability: %s' % ', '.join(sorted(unknown)))
            evidence = row['evidence']
            if not isinstance(evidence, list) or not all(isinstance(e, str) and e.strip() for e in evidence):
                raise ValueError('evidence must be a list of non-empty references')
            if row['status'] == QUALIFIED and not evidence:
                raise ValueError('a qualified build needs evidence references')
            entries.append(MatrixEntry(build.raw, row['adapter_id'], row['status'], frozenset(caps), tuple(evidence)))
        return cls(entries)

    @classmethod
    def load(cls, path):
        with open(path, 'rb') as handle:
            raw = handle.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError('capability matrix exceeds 1 MiB')
        return cls.from_json(json.loads(raw.decode('utf-8')))


def current_abi():
    return platform.python_implementation(), tuple(sys.version_info[:2])


class CompatibilityReport(object):
    __slots__ = ('build', 'family', 'abi', 'probed', 'adapter_id', 'mode', 'reasons', 'evidence')

    write_allowed = False

    def __init__(self, build, family, abi, probed, adapter_id, mode, reasons, evidence):
        self.build = build
        self.family = family
        self.abi = abi
        self.probed = probed
        self.adapter_id = adapter_id
        self.mode = mode
        self.reasons = reasons
        self.evidence = evidence

    @property
    def can_read(self):
        return self.mode in (READ_QUALIFIED, READ_EXPERIMENTAL)

    @property
    def qualified(self):
        return self.mode == READ_QUALIFIED

    def to_dict(self):
        return dict(
            schema=1, build=self.build, family=self.family,
            abi=dict(implementation=self.abi[0], version='.'.join(str(v) for v in self.abi[1])),
            probed_capabilities=sorted(self.probed), adapter_id=self.adapter_id,
            mode=self.mode, qualified=self.qualified, write_allowed=False,
            reasons=list(self.reasons), evidence=list(self.evidence),
        )


def assess(build_string, probed, matrix=None, abi=None, require_abi=True):
    """Return a CompatibilityReport. Never raises for unknown builds.

    `probed` is the set of read capabilities that feature detection confirmed
    at runtime. Capabilities outside READ_CAPABILITIES are ignored and reported,
    never trusted.
    """
    matrix = matrix if matrix is not None else CapabilityMatrix()
    abi = abi if abi is not None else current_abi()
    build = parse_build(build_string)
    probed = frozenset(probed)
    reasons = []
    ignored = probed - READ_CAPABILITIES
    if ignored:
        reasons.append('ignored_unknown_capabilities:' + ','.join(sorted(ignored)))
    probed = probed & READ_CAPABILITIES

    def report(adapter_id, mode, evidence=()):
        return CompatibilityReport(build.raw, build.family, abi, probed, adapter_id, mode, tuple(reasons), tuple(evidence))

    if require_abi and (abi[0] != SUPPORTED_ABI[0] or tuple(abi[1]) != SUPPORTED_ABI[1]):
        reasons.append('abi_not_supported')
        return report(None, REFUSE)

    entry = matrix.get(build.raw)
    if entry is not None and entry.status == BLOCKED:
        reasons.append('build_blocked_in_matrix')
        return report(None, REFUSE, entry.evidence)

    if entry is not None:
        adapter_id = entry.adapter_id
    elif build.family in FAMILY_ADAPTER:
        adapter_id = FAMILY_ADAPTER[build.family]
        reasons.append('build_not_in_matrix')
    else:
        # Unknown family: pick an adapter only from the probe, never by guess.
        candidates = [a for a, needed in sorted(ADAPTER_REQUIREMENTS.items()) if needed <= probed]
        if len(candidates) != 1:
            reasons.append('unknown_build_family')
            reasons.append('no_single_adapter_from_probe' if candidates else 'no_adapter_read_surface')
            return report(None, REFUSE)
        adapter_id = candidates[0]
        reasons.append('unknown_build_family')

    missing = ADAPTER_REQUIREMENTS[adapter_id] - probed
    if missing:
        reasons.append('missing_capabilities:' + ','.join(sorted(missing)))
        return report(None, REFUSE)

    if entry is not None and entry.status == QUALIFIED:
        missing_declared = ADAPTER_REQUIREMENTS[adapter_id] - entry.capabilities
        if not missing_declared:
            return report(adapter_id, READ_QUALIFIED, entry.evidence)
        reasons.append('matrix_entry_incomplete:' + ','.join(sorted(missing_declared)))
    elif entry is not None:
        reasons.append('build_unqualified')
    return report(adapter_id, READ_EXPERIMENTAL, entry.evidence if entry else ())
