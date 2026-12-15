"""Read adapters, one per game family. No adapter has a write path."""
from .legacy import LegacyReadAdapter
from .modern import ModernReadAdapter
from ..capabilities import LEGACY_ADAPTER, MODERN_ADAPTER

ADAPTERS = {LEGACY_ADAPTER: LegacyReadAdapter, MODERN_ADAPTER: ModernReadAdapter}
