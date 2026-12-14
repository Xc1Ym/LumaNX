"""Lossless compaction must preserve incremental builds and survive interruptions."""
from compression import zstd
import contextlib
import hashlib
import json
import shutil
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'Worker'))
from core import Cancelled, Failure, atomic
import compact_cache as cache

TITLE = '0400000000010000'

class CompactCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="compact-中文's-")
        self.library = Path(self.tmp.name).resolve()
        self.c = SimpleNamespace(library=self.library, check=lambda: None,
                                 progress=lambda *a: None, begin=lambda *a: None)
        self.threshold = patch.object(cache, 'MIN_BYTES', 1); self.threshold.start()
        self.root = self.workspace('offline')
    def tearDown(self): self.threshold.stop(); self.tmp.cleanup()
    def workspace(self, name, target='macos'):
        root = self.library/'cache'/TITLE/name; root.mkdir(parents=True)
        atomic(root/'identity.json', dict(game=TITLE, target=target))
        return root
    def file(self, root=None, name='extract/v0/RomFS.img', data=b'game resource' * 4000):
        root = root or self.root; path = root/name; path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data); path.chmod(0o640)
        return path
    def test_deduplicates_mac_and_ios_and_restores_independent_exact_files(self):
        other = self.workspace('ios', target='ios')
        first = self.file(); second = self.file(other); data = first.read_bytes()
        mtime = first.stat().st_mtime_ns
        cache.pack(self.c, self.root); cache.pack(self.c, other)
        objects = list(cache.location(self.c, self.root).glob('*.zst'))
        self.assertEqual(len(objects), 1)
        self.assertFalse(first.exists()); self.assertFalse(second.exists())
        cache.restore(self.c, self.root)
        self.assertEqual(cache.collect(self.c, TITLE), 0)
        cache.restore(self.c, other)
        self.assertEqual(first.read_bytes(), data); self.assertEqual(second.read_bytes(), data)
        self.assertEqual(first.stat().st_mode & 0o777, 0o640)
        self.assertEqual(first.stat().st_mtime_ns, mtime)
        first.write_bytes(b'changed')
        self.assertEqual(second.read_bytes(), data)
        self.assertGreater(cache.collect(self.c, TITLE), 0)
    def test_corrupt_archive_never_replaces_original_or_loses_manifest(self):
        original = self.file(); cache.pack(self.c, self.root)
        obj = next(cache.location(self.c, self.root).glob('*.zst'))
        obj.write_bytes(b'damaged')
        with self.assertRaises((Failure, zstd.ZstdError, EOFError)):
            cache.restore(self.c, self.root)
        self.assertFalse(original.exists())
        self.assertTrue(cache.manifest(self.root)['files'])
        self.assertFalse(list(original.parent.glob('.restore-*')))
        self.file()
        with self.assertRaises((Failure, zstd.ZstdError, EOFError)):
            cache.pack(self.c, self.root)
        self.assertTrue(original.exists())
    def test_checkpoint_mismatch_and_pending_sqlite_wal_are_kept(self):
        image = self.file()
        atomic(self.root/'checkpoints.json', {'unpack': {str(image.relative_to(self.root)): [image.stat().st_size, '0'*64]}})
        database = self.file(name='shader/cache/cas-test.db', data=b'sqlite data')
        self.file(name='shader/cache/cas-test.db-wal', data=b'pending transaction')
        self.assertEqual(cache.pack(self.c, self.root)['skippedFiles'], 1)
        self.assertTrue(image.exists()); self.assertTrue(database.exists())
    def test_manifest_is_committed_before_unlink_and_restore_is_resumable(self):
        path = self.file(); real_atomic = cache.atomic
        def interrupt(file, value):
            real_atomic(file, value)
            raise Cancelled()
        with patch.object(cache, 'atomic', side_effect=interrupt):
            with self.assertRaises(Cancelled): cache.pack(self.c, self.root)
        self.assertTrue(path.exists()); self.assertTrue(cache.manifest(self.root)['files'])
        cache.restore(self.c, self.root)
        self.assertEqual(cache.manifest(self.root)['files'], {})
        cache.pack(self.c, self.root)
        def cancel(): raise Cancelled()
        self.c.check = cancel
        with self.assertRaises(Cancelled): cache.restore(self.c, self.root)
        self.c.check = lambda: None
        cache.restore(self.c, self.root)
        self.assertTrue(path.exists())
    def test_bad_paths_and_symlinks_never_archive_outside_files(self):
        outside = self.library/'outside'; outside.write_bytes(b'keep')
        (self.root/'extract').symlink_to(outside.parent, target_is_directory=True)
        cache.pack(self.c, self.root)
        self.assertEqual(outside.read_bytes(), b'keep')
        atomic(self.root/cache.MANIFEST, dict(schema=1, files={'../outside': {}}))
        with self.assertRaises(Failure): cache.restore(self.c, self.root)
    def test_collect_keeps_references_even_if_workspace_identity_is_lost(self):
        self.file(); cache.pack(self.c, self.root)
        (self.root/'identity.json').unlink()
        self.assertEqual(cache.collect(self.c, TITLE), 0)
        self.assertEqual(len(list(cache.location(self.c, self.root).glob('*.zst'))), 1)
    def test_disk_full_and_post_build_maintenance_failure_leave_build_usable(self):
        path = self.file()
        with patch.object(cache.shutil, 'disk_usage', return_value=SimpleNamespace(free=0)):
            self.assertEqual(cache.pack(self.c, self.root)['skippedFiles'], 1)
        self.assertTrue(path.exists())
        self.c.lock = lambda *a: contextlib.nullcontext()
        self.c.game = lambda: dict(id=TITLE)
        self.c.emit = lambda *a: None
        self.c.buildGraph = SimpleNamespace(root=self.root)
        for error in (OSError('full drive'), EOFError('truncated archive'), Cancelled()):
            with self.subTest(error=type(error).__name__), patch.object(cache, 'pack', side_effect=error):
                result = cache.after_build(lambda c: dict(path='installed'))(self.c)
                self.assertEqual(result, dict(path='installed'))
    def runtime(self, payload):
        root = self.library/'games'/TITLE/'releases'/'installed'
        root.mkdir(parents=True, exist_ok=True)
        (root/'romfs.img').write_bytes(payload)
        atomic(root/'manifest.json', {'artifacts': {'files': {'romfs.img': [len(payload), hashlib.sha256(payload).hexdigest()]}}})
        return root
    def simulated_clone(self, source, destination):
        shutil.copyfile(source, destination)
        return True
    def test_shared_runtime_uses_independent_clone_and_survives_runtime_removal(self):
        path = self.file(); payload = path.read_bytes(); runtime = self.runtime(payload)
        with patch.object(cache, 'native_clone', side_effect=self.simulated_clone):
            cache.pack(self.c, self.root)
            record = next(iter(cache.manifest(self.root)['files'].values()))
            self.assertEqual(record['codec'], 'raw')
            self.assertFalse(list(cache.location(self.c, self.root).glob('*.zst')))
            shutil.rmtree(runtime)
            cache.restore(self.c, self.root)
        self.assertEqual(path.read_bytes(), payload)
    def test_existing_archive_can_switch_to_shared_clone_transactionally(self):
        path = self.file(); payload = path.read_bytes(); cache.pack(self.c, self.root)
        self.runtime(payload)
        with patch.object(cache, 'native_clone', side_effect=self.simulated_clone):
            self.assertEqual(cache.share_existing(self.c, self.root), 1)
        store = cache.location(self.c, self.root)
        self.assertEqual(len(list(store.glob('*.zst'))), 1)
        self.assertEqual(len(list(store.glob('*.raw'))), 1)
        cache.collect(self.c, TITLE)
        self.assertFalse(list(store.glob('*.zst')))
        self.assertEqual(len(list(store.glob('*.raw'))), 1)
        cache.restore(self.c, self.root)
        self.assertEqual(path.read_bytes(), payload)

    def test_restore_requires_space_and_never_discards_the_only_cached_copy(self):
        path = self.file(); cache.pack(self.c, self.root)
        before = cache.manifest(self.root)
        with patch.object(cache.shutil, 'disk_usage', return_value=SimpleNamespace(free=0)):
            with self.assertRaisesRegex(Failure, 'Not enough space'):
                cache.restore(self.c, self.root)
        self.assertFalse(path.exists())
        self.assertEqual(cache.manifest(self.root), before)
        cache.restore(self.c, self.root)
        self.assertTrue(path.exists())

    def test_hard_kill_temporary_files_are_cleaned_without_touching_objects(self):
        path = self.file(); cache.pack(self.c, self.root)
        partial = self.root/('.cache-restore-' + 'a'*32); partial.write_bytes(b'partial')
        store = cache.location(self.c, self.root)
        abandoned = store/('.pack-' + 'b'*32); abandoned.write_bytes(b'partial archive')
        cache.restore(self.c, self.root)
        self.assertFalse(partial.exists()); self.assertTrue(path.exists())
        cache.collect(self.c, TITLE)
        self.assertFalse(abandoned.exists())

    def test_stage_hashes_are_unchanged_after_pack_restore(self):
        path = self.file(); data = path.read_bytes()
        record = [len(data), hashlib.sha256(data).hexdigest()]
        atomic(self.root/'checkpoints.json', {'unpack': {str(path.relative_to(self.root)): record}})
        checkpoint = (self.root/'checkpoints.json').read_bytes()
        cache.pack(self.c, self.root); cache.restore(self.c, self.root)
        self.assertEqual((self.root/'checkpoints.json').read_bytes(), checkpoint)
        self.assertEqual([path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest()], record)

    def test_collect_removes_only_unreferenced_raw_and_compressed_objects(self):
        path = self.file(); payload = path.read_bytes()
        self.runtime(payload)
        with patch.object(cache, 'native_clone', side_effect=self.simulated_clone):
            cache.pack(self.c, self.root)
        store = cache.location(self.c, self.root)
        retained = next(store.glob('*.raw'))
        raw = store / ('a'*64 + '.raw'); raw.write_bytes(b'unused raw')
        compressed = store / ('b'*64 + '.zst'); compressed.write_bytes(b'unused compressed')
        unrelated = store / 'keep.raw'; unrelated.write_bytes(b'unknown file')
        self.assertEqual(cache.collect(self.c, TITLE), len(b'unused rawunused compressed'))
        self.assertTrue(retained.exists()); self.assertTrue(unrelated.exists())
        self.assertFalse(raw.exists()); self.assertFalse(compressed.exists())
        with patch.object(cache, 'native_clone', side_effect=self.simulated_clone):
            cache.restore(self.c, self.root)
        self.assertEqual(path.read_bytes(), payload)
