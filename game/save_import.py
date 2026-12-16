"""Save importer: non-destructive inspection of a copied .save (issue #19).

What this module does, on a copy only:
- requires the caller to name the protected folders (at least the live Saves
  folder), refuses any path inside them, any symlink in the path, and any file
  with more than one hard link, opens the file read-only, never writes;
- checks the file identity (device, inode, size, modification time) at open
  and at the end, and hashes it in chunks before and after reading, so a
  change or a swap during import is detected and refused;
- reads the DBPF container header and resource index with bounds checks and
  fixed limits on index size and entry count, independent of the file size,
  and turns malformed input into SaveImportError, never a crash;
- records provenance: SHA-256, size, slot from the file name, and the build,
  lineage and branch as declared by the player (the build is not read from the
  file yet).

What it does not do: it does not decode the save game data inside the
container. Relationship extraction comes from an external extractor's JSON
(see load_extraction). TS4 Save Data Reader is GPL-3.0 (license checked in
the cross-review of PR #44); it is only considered as a separate external
tool, with no code incorporated and no coupled distribution.
"""
import hashlib
import os
import re
import struct

from .build import parse_build
from .model import (Capture, CaptureContext, Observation, UNION_STATES, opaque_id, sim_id,
                    union_key, utc_timestamp)

DEFAULT_MAX_BYTES = 2 * 1024 ** 3
CHUNK = 1024 * 1024
HEADER_SIZE = 96
MAX_INDEX_BYTES = 64 * 1024 * 1024
MAX_INDEX_ENTRIES = 1000000
_SLOT_RE = re.compile(r'Slot_([0-9A-Fa-f]{8})\.save(?:\.ver([0-9]))?')
EXTRACTION_KIND = 'genealogy-guardian/save-extraction'
EXTRACTOR_ADAPTER = 'save-extraction/1'
COMPRESSION_NAMES = {0x0000: 'none', 0x5A42: 'zlib', 0xFFFF: 'streamable', 0xFFFE: 'internal', 0xFFE0: 'deleted'}


class SaveImportError(ValueError):
    """Controlled refusal: malformed file, unsafe path, or change during import."""


def _inside(path, folder):
    path = os.path.normcase(os.path.realpath(path))
    folder = os.path.normcase(os.path.realpath(folder))
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:  # different drives on Windows
        return False


def _fingerprint(handle, size):
    digest = hashlib.sha256()
    handle.seek(0)
    remaining = size
    while remaining:
        block = handle.read(min(CHUNK, remaining))
        if not block:
            raise SaveImportError('file shorter than its reported size')
        digest.update(block)
        remaining -= len(block)
    if handle.read(1):
        raise SaveImportError('file grew during import')
    return digest.hexdigest()


def _read_at(handle, size, offset, length):
    if offset < 0 or length < 0 or offset + length > size:
        raise SaveImportError('read outside the file')
    handle.seek(offset)
    data = handle.read(length)
    if len(data) != length:
        raise SaveImportError('truncated read')
    return data


def parse_dbpf(handle, size):
    """Structural DBPF 2.x reader: header and resource index only."""
    if size < HEADER_SIZE:
        raise SaveImportError('file too small for a DBPF header')
    header = _read_at(handle, size, 0, HEADER_SIZE)
    if header[:4] != b'DBPF':
        raise SaveImportError('not a DBPF container')
    major, minor = struct.unpack_from('<II', header, 4)
    if major != 2:
        raise SaveImportError('unsupported DBPF version %d.%d' % (major, minor))
    count, = struct.unpack_from('<I', header, 36)
    index_size, = struct.unpack_from('<I', header, 44)
    index_pos, = struct.unpack_from('<I', header, 64)
    if index_pos == 0:
        index_pos, = struct.unpack_from('<I', header, 40)
    if count == 0:
        return dict(version='%d.%d' % (major, minor), entries=0, types={}, compression={})
    if count > MAX_INDEX_ENTRIES:
        raise SaveImportError('index entry count above the fixed limit')
    if index_pos < HEADER_SIZE or index_size < 4 or index_size > MAX_INDEX_BYTES:
        raise SaveImportError('index position or size out of range')
    index = _read_at(handle, size, index_pos, index_size)
    flags, = struct.unpack_from('<I', index, 0)
    if flags & ~0x7:
        raise SaveImportError('unknown index flags')
    offset = 4
    constant = []
    for bit in (1, 2, 4):
        if flags & bit:
            if offset + 4 > index_size:
                raise SaveImportError('truncated index header')
            constant.append(struct.unpack_from('<I', index, offset)[0])
            offset += 4
        else:
            constant.append(None)
    per_entry_min = 4 * (3 - sum(1 for c in constant if c is not None)) + 16
    if count * per_entry_min > index_size - offset:
        raise SaveImportError('index entry count does not fit the index size')
    types, compression = {}, {}
    for _ in range(count):
        fields = []
        for value in constant:
            if value is None:
                if offset + 4 > index_size:
                    raise SaveImportError('truncated index entry')
                value = struct.unpack_from('<I', index, offset)[0]
                offset += 4
            fields.append(value)
        if offset + 16 > index_size:
            raise SaveImportError('truncated index entry')
        _instance_low, position, file_size, _mem_size = struct.unpack_from('<IIII', index, offset)
        offset += 16
        kind = 0x0000
        if file_size & 0x80000000:
            if offset + 4 > index_size:
                raise SaveImportError('truncated index entry')
            kind, _committed = struct.unpack_from('<HH', index, offset)
            offset += 4
        stored = file_size & 0x7FFFFFFF
        if kind != 0xFFE0 and (position < HEADER_SIZE or position + stored > size):
            raise SaveImportError('resource points outside the file')
        type_hex = '%08X' % fields[0]
        types[type_hex] = types.get(type_hex, 0) + 1
        name = COMPRESSION_NAMES.get(kind, 'unknown')
        compression[name] = compression.get(name, 0) + 1
    if offset != index_size:
        raise SaveImportError('index size does not match its entries')
    return dict(version='%d.%d' % (major, minor), entries=count, types=types, compression=compression)


class SaveInspection(object):
    __slots__ = ('file_name', 'sha256', 'size', 'slot_from_name', 'backup_generation',
                 'declared_build', 'container')

    def to_dict(self):
        return dict(kind='genealogy-guardian/save-inspection', schema=1, file_name=self.file_name,
                    sha256=self.sha256, size=self.size, slot_from_name=self.slot_from_name,
                    backup_generation=self.backup_generation, declared_build=self.declared_build,
                    build_source='declared', container=self.container, read_only=True,
                    content_decoded=False)


def _has_symlink(path):
    current = os.path.abspath(path)
    while True:
        if os.path.islink(current):
            return True
        parent = os.path.dirname(current)
        if parent == current:
            return False
        current = parent


def _identity(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def inspect_save_copy(path, declared_build, protected_dirs, max_bytes=DEFAULT_MAX_BYTES):
    """Inspect a copied save without changing it. Raises SaveImportError.

    protected_dirs must name at least the live Saves folder: the copy has to be
    outside every one of them.
    """
    build = parse_build(declared_build)
    protected_dirs = list(protected_dirs or ())
    if not protected_dirs:
        raise SaveImportError('name the protected folders (at least the live Saves folder)')
    if _has_symlink(path):
        raise SaveImportError('symlinks are refused anywhere in the path; give the copied file itself')
    for folder in protected_dirs:
        if _inside(path, folder):
            raise SaveImportError('this file is inside a protected folder; import a copy instead')
    if not os.path.isfile(path):
        raise SaveImportError('not a regular file')
    before = os.stat(path)
    if before.st_nlink > 1:
        raise SaveImportError('the file has other hard links; it may be the original save')
    if before.st_size > max_bytes:
        raise SaveImportError('file exceeds the import byte budget; no truncation')
    with open(path, 'rb') as handle:
        if _identity(os.fstat(handle.fileno())) != _identity(before):
            raise SaveImportError('the file changed between check and open')
        first = _fingerprint(handle, before.st_size)
        container = parse_dbpf(handle, before.st_size)
        second = _fingerprint(handle, before.st_size)
        opened_end = os.fstat(handle.fileno())
    after = os.stat(path)
    if first != second or not (_identity(before) == _identity(opened_end) == _identity(after)):
        raise SaveImportError('the file changed during import; nothing was recorded')
    name = os.path.basename(path)
    match = _SLOT_RE.fullmatch(name)
    result = SaveInspection()
    result.file_name = name
    result.sha256 = first
    result.size = before.st_size
    result.slot_from_name = 'Slot_' + match.group(1).upper() if match else None
    result.backup_generation = int(match.group(2)) if match and match.group(2) else None
    result.declared_build = build.raw
    result.container = container
    return result


class OfflineReport(object):
    """Stands in for a CompatibilityReport when the source is an extracted file."""

    qualified = False
    write_allowed = False
    adapter_id = EXTRACTOR_ADAPTER
    mode = 'offline_extraction'

    def __init__(self, build):
        parsed = parse_build(build)
        self.build = parsed.raw
        self.family = parsed.family


def load_extraction(data, inspection, context):
    """Validate an external extractor's JSON against one inspected file.

    Expected shape (schema 2, no other keys):
    {"kind": "genealogy-guardian/save-extraction", "schema": 2,
     "source_sha256": <sha of the inspected copy>, "extractor": "<name>",
     "extractor_version": "<version>", "extracted_at_utc": "...Z",
     "original_captured_at_utc": "...Z" or null,
     "sims": [ids], "parents": [{"parent","child"}], "unions": [{"a","b","state"}]}

    The SHA-256 ties the extraction to the exact bytes inspected; it does not
    attest the extracted content nor the lineage, which stay declared. When the
    original capture date is unknown the result is archive-only: no snapshot
    chronology is built from it. The coverage of an external extraction is
    never 'complete'.
    """
    if not isinstance(context, CaptureContext):
        raise TypeError('context must be a CaptureContext')
    keys = {'kind', 'schema', 'source_sha256', 'extractor', 'extractor_version', 'extracted_at_utc',
            'original_captured_at_utc', 'sims', 'parents', 'unions'}
    if not isinstance(data, dict) or set(data) != keys:
        raise SaveImportError('extraction has missing or unknown fields')
    if data['kind'] != EXTRACTION_KIND or type(data['schema']) is not int or data['schema'] != 2:
        raise SaveImportError('unsupported extraction kind or schema')
    if data['source_sha256'] != inspection.sha256:
        raise SaveImportError('extraction does not come from the inspected copy')
    if inspection.slot_from_name and inspection.slot_from_name != context.slot_id:
        raise SaveImportError('slot in the file name differs from the declared slot')
    try:
        extractor = opaque_id(data['extractor'], 'extractor')
        version = opaque_id(data['extractor_version'], 'extractor_version')
        extracted_at = utc_timestamp(data['extracted_at_utc'])
        original = data['original_captured_at_utc']
        if original is not None:
            original = utc_timestamp(original)
            if original > extracted_at:
                raise SaveImportError('original capture date is after the extraction date')
        if not all(isinstance(data[k], list) for k in ('sims', 'parents', 'unions')):
            raise SaveImportError('sims, parents and unions must be lists')
        obs = Observation()
        for value in data['sims']:
            obs.sims.add(sim_id(value))
        for row in data['parents']:
            if not isinstance(row, dict) or set(row) != {'parent', 'child'}:
                raise SaveImportError('bad parent row')
            parent, child = sim_id(row['parent']), sim_id(row['child'])
            if parent == child:
                raise SaveImportError('self parent in extraction')
            obs.parents.add((parent, child))
        states = {}
        for row in data['unions']:
            if not isinstance(row, dict) or set(row) != {'a', 'b', 'state'} or row['state'] not in UNION_STATES:
                raise SaveImportError('bad union row')
            states.setdefault(union_key(row['a'], row['b']), set()).add(row['state'])
    except SaveImportError:
        raise
    except (TypeError, ValueError) as error:
        raise SaveImportError(str(error))
    for parent, child in sorted(obs.parents):
        if parent not in obs.sims:
            obs.anomaly('parent_not_loaded', parent=parent, child=child)
        if child not in obs.sims:
            obs.anomaly('child_not_loaded', parent=parent, child=child)
    for (a, b), found in sorted(states.items()):
        for sid in (a, b):
            if sid not in obs.sims:
                obs.anomaly('union_endpoint_not_loaded', a=a, b=b, missing=sid)
        if len(found) == 1:
            obs.unions[(a, b)] = found.pop()
        else:
            obs.union_conflicts[(a, b)] = sorted(found)
            obs.anomaly('union_conflict', a=a, b=b, states=sorted(found))
    children = {}
    for parent, child in obs.parents:
        children.setdefault(child, set()).add(parent)
    for child, parents in sorted(children.items()):
        if len(parents) > 2:
            obs.anomaly('more_than_two_parents', sim=child, count=len(parents))
    provenance = dict(source='external_extraction', extractor=extractor, extractor_version=version,
                      extracted_at_utc=extracted_at, original_captured_at_utc=original,
                      source_sha256=inspection.sha256, source_size=inspection.size,
                      source_file_name=inspection.file_name, build_source='declared',
                      content_attested=False, lineage_source='declared')
    notes = ['not_qualified_in_game']
    if original is None:
        notes.append('archive_only:capture_date_unknown')
    return Capture(context, OfflineReport(inspection.declared_build), obs.freeze(), original, notes, provenance)
