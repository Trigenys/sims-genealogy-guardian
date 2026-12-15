"""Legacy read adapter, builds before 1.121.342 (issue #15).

Parents come from the per-Sim genealogy data. Not qualified in-game: the real
binding and the bit tokens must be confirmed on an exact late-2025 build.
"""
from ..capabilities import LEGACY_ADAPTER
from .base import BaseReadAdapter


class LegacyReadAdapter(BaseReadAdapter):
    adapter_id = LEGACY_ADAPTER
    parent_surface = 'genealogy_parents'
