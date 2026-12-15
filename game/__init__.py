"""Game Integration package (lot P02, issues #15 to #19).

Read-only by construction: nothing in this package writes to a save, to the
game or to the player's files. No EA module is imported at import time, so the
package runs under plain CPython 3.7+ for tests. Nothing here is qualified
in-game: synthetic simulators and fixtures are not game evidence.
"""

PACKAGE_SCHEMA = 1
WRITE_CAPABLE = False
