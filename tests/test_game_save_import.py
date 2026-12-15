"""Save importer (issue #19). Synthetic DBPF files only, never a real save."""
import os
import shutil
import struct
import tempfile
import unittest

from game import save_import as si
from game.model import CaptureContext
import guardian

BUILD = '1.120.250.1020'


def dbpf(entries=((0x0000000D, 0, 1, b'payload-1'), (0x0000000D, 0, 2, b'payload-22')),
         flags=0, major=2, extended=True, count=None, index_size=None, bad_position=False):
    header = bytearray(96)
    header[0:4] = b'DBPF'
    struct.pack_into('<II', header, 4, major, 1)
    body = bytearray()
    positions = []
    for _, _, _, payload in entries:
        positions.append(96 + len(body))
        body += payload
    index = bytearray(struct.pack('<I', flags))
    if flags & 1:
        index += struct.pack('<I', entries[0][0])
    for (rtype, group, inst, payload), pos in zip(entries, positions):
        if not flags & 1:
            index += struct.pack('<I', rtype)
        index += struct.pack('<III', group, 0, inst)
        if bad_position:
            pos = 10 ** 6
        size = len(payload) | (0x80000000 if extended else 0)
        index += struct.pack('<III', pos, size, len(payload))
        if extended:
            index += struct.pack('<HH', 0x0000, 1)
    index_pos = 96 + len(body)
    struct.pack_into('<I', header, 36, len(entries) if count is None else count)
    struct.pack_into('<I', header, 44, len(index) if index_size is None else index_size)
    struct.pack_into('<I', header, 64, index_pos)
    return bytes(header + body + index)


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.live = os.path.join(self.tmp, 'Saves')
        os.mkdir(self.live)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    @staticmethod
    def read(path):
        with open(path, 'rb') as f:
            return f.read()

    def write(self, data, name='Slot_0000000a.save', folder=None):
        path = os.path.join(folder or self.tmp, name)
        with open(path, 'wb') as f:
            f.write(data)
        return path


class InspectTests(Files):
    def test_reads_copy_without_change(self):
        path = self.write(dbpf())
        before = (os.stat(path).st_mtime_ns, self.read(path))
        r = si.inspect_save_copy(path, BUILD, protected_dirs=[self.live])
        self.assertEqual(before, (os.stat(path).st_mtime_ns, self.read(path)))
        d = r.to_dict()
        self.assertEqual(d['slot_from_name'], 'Slot_0000000A')
        self.assertEqual(d['container'], dict(version='2.1', entries=2, types={'0000000D': 2}, compression={'none': 2}))
        self.assertEqual(d['build_source'], 'declared')
        self.assertFalse(d['content_decoded'])
        self.assertNotIn(self.tmp, str(d))   # only the file name, no local path

    def test_backup_generation_and_constant_type(self):
        r = si.inspect_save_copy(self.write(dbpf(flags=1), 'Slot_00000002.save.ver3'), BUILD)
        self.assertEqual((r.slot_from_name, r.backup_generation), ('Slot_00000002', 3))

    def test_non_extended_entries(self):
        r = si.inspect_save_copy(self.write(dbpf(extended=False)), BUILD)
        self.assertEqual(r.container['entries'], 2)

    def test_protected_folder_refused(self):
        path = self.write(dbpf(), folder=self.live)
        with self.assertRaises(si.SaveImportError):
            si.inspect_save_copy(path, BUILD, protected_dirs=[self.live])

    @unittest.skipUnless(hasattr(os, 'symlink'), 'no symlink support')
    def test_symlink_refused(self):
        target = self.write(dbpf(), folder=self.live)
        link = os.path.join(self.tmp, 'Slot_00000001.save')
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest('symlink not permitted')
        with self.assertRaises(si.SaveImportError):
            si.inspect_save_copy(link, BUILD)

    def test_malformed_files(self):
        good = dbpf()
        cases = {
            'empty': b'',
            'short': b'DBPF',
            'magic': b'XXXX' + good[4:],
            'version': dbpf(major=3),
            'truncated': good[:-3],
            'count_overflow': dbpf(count=10 ** 8),
            'index_size': dbpf(index_size=4),
            'outside': dbpf(bad_position=True),
            'trailing_index': dbpf(index_size=72) + b'\0' * 4,
        }
        for name, data in cases.items():
            with self.assertRaises(si.SaveImportError, msg=name):
                si.inspect_save_copy(self.write(data), BUILD)

    def test_byte_budget(self):
        with self.assertRaises(si.SaveImportError):
            si.inspect_save_copy(self.write(dbpf()), BUILD, max_bytes=10)

    def test_declared_build_required(self):
        with self.assertRaises(ValueError):
            si.inspect_save_copy(self.write(dbpf()), '')


class ExtractionTests(Files):
    def setUp(self):
        Files.setUp(self)
        self.inspection = si.inspect_save_copy(self.write(dbpf()), BUILD)
        self.ctx = CaptureContext('lineage-a', 'branch-main', 'Slot_0000000A')

    def data(self, **change):
        base = dict(kind=si.EXTRACTION_KIND, schema=1, source_sha256=self.inspection.sha256,
                    extractor='external-extractor/0.1', extracted_at_utc='2026-12-15T20:00:00Z',
                    sims=['1', '2', '3'], parents=[dict(parent='1', child='3'), dict(parent='7', child='3')],
                    unions=[dict(a='2', b='1', state='married')])
        base.update(change)
        return base

    def test_valid_extraction_to_capture(self):
        cap = si.load_extraction(self.data(), self.inspection, self.ctx)
        doc = cap.to_dict()
        self.assertEqual((doc['mode'], doc['adapter_id'], doc['qualified']),
                         ('offline_extraction', si.EXTRACTOR_ADAPTER, False))
        self.assertEqual(doc['unions'], [dict(a='1', b='2', state='married')])
        self.assertIn(dict(code='parent_not_loaded', parent='7', child='3'), doc['anomalies'])
        self.assertIn('source_sha256:' + self.inspection.sha256, doc['source_notes'])
        guardian.normalize(cap.to_core_snapshot())

    def test_extraction_refusals(self):
        bad = [
            self.data(source_sha256='0' * 64),
            self.data(schema=2),
            self.data(kind='other'),
            dict(self.data(), extra=1),
            self.data(sims=['01']),
            self.data(parents=[dict(parent='1', child='1')]),
            self.data(unions=[dict(a='1', b='2', state='engaged')]),
            self.data(unions=[dict(a='1', b='2', state='married'), dict(a='2', b='1', state='divorced')]),
            self.data(extracted_at_utc='yesterday'),
            self.data(sims='1,2'),
        ]
        for i, data in enumerate(bad):
            with self.assertRaises(si.SaveImportError, msg=str(i)):
                si.load_extraction(data, self.inspection, self.ctx)

    def test_slot_mismatch_refused(self):
        with self.assertRaises(si.SaveImportError):
            si.load_extraction(self.data(), self.inspection, CaptureContext('lineage-a', 'branch-main', 'Slot_00000002'))


if __name__ == '__main__':
    unittest.main()
