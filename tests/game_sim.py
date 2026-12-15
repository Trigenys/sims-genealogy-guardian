"""Synthetic game simulator for the game/ tests. Not game evidence.

Implements game.source.ReadSource over plain dicts. Every call is logged and
the internal state can be hashed, so tests can show the adapters only read.
"""
import copy
import hashlib
import json

from game.source import ReadSource

ALL_SURFACES = frozenset(['sim_ids', 'genealogy_parents', 'family_graph_parents', 'relationship_bits'])


class SimulatedGame(ReadSource):
    def __init__(self, build, sims=(), genealogy=None, graph=None, bits=None,
                 surfaces=ALL_SURFACES, failing=()):
        self._state = dict(
            build=build,
            sims=list(sims),
            genealogy={str(k): list(v) for k, v in (genealogy or {}).items()},
            graph={str(k): list(v) for k, v in (graph or {}).items()},
            bits={str(k): [list(p) for p in v] for k, v in (bits or {}).items()},
        )
        self.surfaces = frozenset(surfaces)
        self.failing = set(failing)    # (surface, sim_id) pairs that raise RuntimeError
        self.calls = []

    def state_digest(self):
        return hashlib.sha256(json.dumps(self._state, sort_keys=True).encode()).hexdigest()

    def _guard(self, surface, sim=None):
        self.calls.append((surface, sim))
        if surface not in self.surfaces:
            raise NotImplementedError(surface)
        if (surface, sim) in self.failing or (surface, None) in self.failing:
            raise RuntimeError('simulated failure')

    def game_build(self):
        self.calls.append(('game_build', None))
        return self._state['build']

    def sim_ids(self):
        self._guard('sim_ids')
        return tuple(copy.deepcopy(self._state['sims']))

    def genealogy_parents(self, sim_id):
        self._guard('genealogy_parents', sim_id)
        return tuple(self._state['genealogy'].get(str(sim_id), ()))

    def family_graph_parents(self, sim_id):
        self._guard('family_graph_parents', sim_id)
        return tuple(self._state['graph'].get(str(sim_id), ()))

    def relationship_bits(self, sim_id):
        self._guard('relationship_bits', sim_id)
        return tuple(tuple(p) for p in self._state['bits'].get(str(sim_id), ()))


LEGACY_BUILD = '1.120.250.1020'
MODERN_BUILD = '1.121.342.1020'
GAME_ABI = ('CPython', (3, 7))
