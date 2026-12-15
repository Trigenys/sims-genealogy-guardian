"""Read surface that a game binding must implement (issues #15, #16).

This is the only seam between the adapters and the game. A binding to the real
EA modules is not part of this package yet: it has to be written and checked
against an exact build on a copied save (#15, #16), then recorded in the
capability matrix. Tests use a simulator implementing this interface.

Every method is a read. A binding must not cache writes, schedule work, or
touch the save. Unsupported surfaces raise NotImplementedError, which the probe
turns into a missing capability rather than a failure.
"""


class ReadSource(object):
    """Abstract read-only view of one loaded game."""

    def game_build(self):
        """Exact build string reported by the running game."""
        raise NotImplementedError

    def sim_ids(self):
        """Iterable of the Sim IDs currently known to the game (ints or decimal strings)."""
        raise NotImplementedError

    def genealogy_parents(self, sim_id):
        """Parents from the per-Sim genealogy data (Legacy surface)."""
        raise NotImplementedError

    def family_graph_parents(self, sim_id):
        """Parents from the 2026 family graph (Modern surface)."""
        raise NotImplementedError

    def relationship_bits(self, sim_id):
        """Iterable of (other_sim_id, bit_token) pairs as opaque tokens."""
        raise NotImplementedError


READ_METHODS = ('game_build', 'sim_ids', 'genealogy_parents', 'family_graph_parents', 'relationship_bits')


class ReadOnlyView(object):
    """Exposes only READ_METHODS of a source, so adapters cannot reach anything else."""

    __slots__ = ('_source',)

    def __init__(self, source):
        object.__setattr__(self, '_source', source)

    def __getattr__(self, name):
        if name not in READ_METHODS:
            raise AttributeError('read-only view does not expose %r' % name)
        return getattr(object.__getattribute__(self, '_source'), name)

    def __setattr__(self, name, value):
        raise AttributeError('read-only view is immutable')
