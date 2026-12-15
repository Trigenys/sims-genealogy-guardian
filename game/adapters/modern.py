"""Modern read adapter, builds 1.121.342 and later (issue #16).

Parents come from the 2026 family graph. Taking the graph as the source is a
working hypothesis until #16 shows which store is authoritative after a reload.
When the per-Sim genealogy surface is also readable, each disagreement is
reported (strategy case B) and nothing is reconciled.
"""
from ..capabilities import MODERN_ADAPTER
from ..model import sim_id
from .base import BaseReadAdapter


class ModernReadAdapter(BaseReadAdapter):
    adapter_id = MODERN_ADAPTER
    parent_surface = 'family_graph_parents'

    def extra_checks(self, obs):
        for sid in sorted(obs.sims, key=int):
            try:
                legacy = {sim_id(p) for p in self.source.genealogy_parents(int(sid))}
            except NotImplementedError:
                obs.anomaly('genealogy_surface_absent')
                return
            except Exception as error:
                obs.anomaly('read_error', surface='genealogy_parents', sim=sid, error=type(error).__name__)
                continue
            graph = {p for p, c in obs.parents if c == sid}
            if legacy != graph:
                obs.anomaly('graph_genealogy_mismatch', sim=sid,
                            graph_only=sorted(graph - legacy, key=int),
                            genealogy_only=sorted(legacy - graph, key=int))
