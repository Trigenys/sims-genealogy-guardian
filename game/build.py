"""Game build parsing and family classification (issue #17).

The Legacy/Modern boundary is the 1.121.342 patch named in docs/strategy.md.
The family is only a hint used to pick a candidate adapter; it never qualifies
a build. Qualification is per exact build in the capability matrix.
"""
import re

MODERN_BOUNDARY = (1, 121, 342)

LEGACY = 'legacy'
MODERN = 'modern'
UNKNOWN = 'unknown'

_BUILD_RE = re.compile(r'^([0-9]{1,5})\.([0-9]{1,5})\.([0-9]{1,6})(?:\.([0-9]{1,6}))?$')


class GameBuild(object):
    """An exact game build string and its parsed numeric parts."""

    __slots__ = ('raw', 'parts')

    def __init__(self, raw, parts):
        self.raw = raw
        self.parts = parts

    @property
    def family(self):
        if self.parts is None:
            return UNKNOWN
        return MODERN if self.parts[:3] >= MODERN_BOUNDARY else LEGACY

    def __eq__(self, other):
        return isinstance(other, GameBuild) and self.raw == other.raw

    def __hash__(self):
        return hash(self.raw)

    def __repr__(self):
        return 'GameBuild(%r, family=%r)' % (self.raw, self.family)


def parse_build(value):
    """Parse a build string such as '1.121.342.1020'.

    Unparseable or unusual input gives family 'unknown' instead of an error, so
    the Compatibility Engine can fall back to a safe decision. Non-string or
    empty input is refused.
    """
    if not isinstance(value, str):
        raise ValueError('game build must be a string')
    raw = value.strip()
    if not raw or len(raw) > 64 or raw != value:
        raise ValueError('game build must be a non-empty trimmed string up to 64 chars')
    match = _BUILD_RE.fullmatch(raw)
    if not match:
        return GameBuild(raw, None)
    parts = tuple(int(group) for group in match.groups() if group is not None)
    canonical = '.'.join(str(part) for part in parts)
    if canonical != raw:
        # Leading zeros or other non-canonical spellings are not trusted.
        return GameBuild(raw, None)
    return GameBuild(raw, parts)
