"""Read-only capture of one loaded slot (issues #15, #16, #17).

capture() probes the source, asks the Compatibility Engine for a decision, runs
the selected read adapter and returns a Capture with its provenance. A refusal
raises CaptureRefused with the report. There is no write path to fall back to.
"""
from . import adapters as _adapters
from .capabilities import assess
from .model import Capture, CaptureContext
from .probe import probe


class CaptureRefused(Exception):
    def __init__(self, report):
        Exception.__init__(self, 'capture refused: ' + ', '.join(report.reasons))
        self.report = report


def capture(source, context, captured_at_utc, matrix=None, abi=None, union_bits=None):
    if not isinstance(context, CaptureContext):
        raise TypeError('context must be a CaptureContext')
    probed = probe(source)
    report = assess(probed.build, probed.capabilities, matrix=matrix, abi=abi)
    if not report.can_read:
        raise CaptureRefused(report)
    adapter = _adapters.ADAPTERS[report.adapter_id](source, union_bits=union_bits)
    observation = adapter.read()
    notes = ['probe:' + error for error in probed.errors]
    if not report.qualified:
        notes.append('not_qualified_in_game')
    return Capture(context, report, observation, captured_at_utc, notes)
