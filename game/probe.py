"""Feature detection on a ReadSource (issue #17).

A capability counts as present only if a real read call returns without
NotImplementedError. The probe reads; it never writes and never retries a
failing surface. Errors other than NotImplementedError are kept as reasons.
"""
from .capabilities import (READ_FAMILY_GRAPH, READ_GENEALOGY, READ_RELBITS, READ_SIM_IDS)
from .source import ReadOnlyView


class ProbeResult(object):
    __slots__ = ('build', 'capabilities', 'errors')

    def __init__(self, build, capabilities, errors):
        self.build = build
        self.capabilities = frozenset(capabilities)
        self.errors = tuple(errors)


def probe(source):
    view = ReadOnlyView(source)
    caps, errors = set(), []
    build = view.game_build()
    try:
        ids = list(view.sim_ids())
        caps.add(READ_SIM_IDS)
    except NotImplementedError:
        ids = []
    except Exception as error:
        ids = []
        errors.append('sim_ids:' + type(error).__name__)
    sample = ids[0] if ids else None
    checks = (
        (READ_GENEALOGY, 'genealogy_parents'),
        (READ_FAMILY_GRAPH, 'family_graph_parents'),
        (READ_RELBITS, 'relationship_bits'),
    )
    for capability, method in checks:
        if sample is None:
            errors.append(method + ':no_sample_sim')
            continue
        try:
            list(getattr(view, method)(int(sample)))
            caps.add(capability)
        except NotImplementedError:
            pass
        except Exception as error:
            errors.append(method + ':' + type(error).__name__)
    return ProbeResult(build, caps, errors)
