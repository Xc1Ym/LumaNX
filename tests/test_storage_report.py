"""Read-only storage estimates and retention candidates."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'Worker'))
from core import Context
import compact_cache
import storage_report as storage


class StorageReportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.library = self.root/'library'
        self.private = self.root/'private'
        self.library.mkdir()
        self.c = Context(dict(operation='storageReport', library=str(self.library), privateRoot=str(self.private)))

    def write(self, root, path, data=b'x' * 8192, age=0):
        file = root/path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
        when = time.time() - age * storage.DAY
        os.utime(file, (when, when))
        return file

    def test_usage_counts_hardlinks_once_and_does_not_follow_symlinks(self):
        game = self.write(self.library, 'games/runtime')
        source = self.library/'sources'
        source.mkdir()
        os.link(game, source/'another-name')
        outside = self.write(self.root, 'outside/file')
        (source/'outside').symlink_to(outside.parent)
        (self.library/'mappings').symlink_to(outside.parent)
        with patch.object(storage, 'clone_info', return_value=None):
            report = storage.usage(self.c)
        self.assertEqual(report['runtimes'], game.stat().st_blocks * 512)
        self.assertEqual(report['sources'], 0)
        self.assertEqual(report['other'], 0)
        self.assertEqual(report['total'], report['runtimes'] + report['logs'])

    def test_offline_library_is_unknown_while_app_usage_is_still_available(self):
        self.c.r['libraryId'] = 'configured-library'
        self.library.rmdir()
        self.write(self.private, 'logs/old.log', age=31)
        report = storage.report(self.c)
        self.assertIsNone(report['usage']['runtimes'])
        self.assertIsNone(report['usage']['total'])
        self.assertIsNone(report['usage']['free'])
        self.assertGreater(report['usage']['logs'], 0)
        self.assertTrue(report['cleanup']['incomplete'])
        self.assertGreater(report['cleanup']['totals']['logs'], 0)

    def test_replacement_disk_is_not_counted_as_the_configured_library(self):
        self.c.r['libraryId'] = 'configured-library'
        self.write(self.library, '.nsmac-library.json', {'id': 'different-library'})
        self.write(self.library, 'games/unrelated')
        report = storage.report(self.c)
        self.assertIsNone(report['usage']['runtimes'])
        self.assertIsNone(report['usage']['free'])
        self.assertTrue(report['cleanup']['incomplete'])

    def test_apfs_clone_shared_blocks_count_once(self):
        original = self.write(self.library, 'games/runtime', data=os.urandom(1 << 20))
        duplicate = self.library/'cache/linked'
        duplicate.parent.mkdir()
        if not compact_cache.native_clone(original, duplicate):
            self.skipTest('APFS cloning is unavailable on this filesystem')
        source_info = storage.clone_info(original)
        self.assertIsNotNone(source_info)
        self.assertNotEqual(source_info[1], 0)
        self.assertEqual(source_info[1], storage.clone_info(duplicate)[1])
        usage = storage.usage(self.c)
        self.assertEqual(usage['runtimes'], original.stat().st_blocks * 512)
        self.assertEqual(usage['buildCache'], 0)

    def test_preview_keeps_active_history_and_never_mutates_files(self):
        old_log = self.write(self.private, 'logs/old.log', age=31)
        self.write(self.private, 'logs/game-title.log', b'active log', age=31)
        for i in range(6):
            self.write(self.private, f'jobs/{i}.json', dict(ended=i,operation='catalog',state='completed'))
        self.write(self.private, 'jobs/active.json', dict(started=0,operation='catalog',state='running'))
        self.write(self.library, 'saves/current')
        self.write(self.library, 'sources/game')
        self.write(self.library, 'mappings/control.json')
        self.write(self.root, 'NAS/remote', age=90)
        current = self.private/'logs/remote-link'
        current.symlink_to(self.root/'NAS')
        def snapshot():
            return {p:p.read_bytes() for p in self.root.rglob('*') if not p.is_symlink() and p.is_file()}
        before = snapshot()
        with patch.object(storage, 'clone_info', return_value=None):
            result = storage.report(self.c)['cleanup']
        self.assertEqual(result['totals'], {'logs':old_log.stat().st_blocks * 512,
                                           'jobs':(self.private/'jobs/0.json').stat().st_blocks * 512})
        self.assertEqual(before, snapshot())

    def test_preview_keeps_referenced_engine_and_compact_objects(self):
        game = '0123456789ABCDEF'
        workspace = f'cache/{game}/workspace'
        current, referenced, previous, extra = ['bundled-' + ch*64 for ch in 'abcd']
        for name, age in ((current,0),(referenced,9),(previous,1),(extra,5)):
            ready = self.write(self.private, f'engines/{name}/ready.json', {})
            os.utime(ready.parent, (time.time()-age*storage.DAY,)*2)
        self.write(self.library, f'{workspace}/engine/.source-ready', referenced.encode())
        keep, orphan = '1'*64, '2'*64
        for name in (keep, orphan):
            self.write(self.library, f'cache/{game}/.compact/objects/{name}.zst', age=2)
        self.write(self.library, f'{workspace}/compact-cache.json', {
            'schema':1, 'files':{'extract/file':{'sha256':keep,'size':100,'mtime':1,'mode':0o600}}
        })
        with patch('engine.inspect_source', return_value={'fingerprint':current}):
            engines = list(storage.engine_candidates(self.c))
        self.assertEqual(engines, [('engines', self.private/'engines'/extra)])
        expected = self.library/f'cache/{game}/.compact/objects/{orphan}.zst'
        self.assertEqual(list(storage.compact_candidates(self.c,time.time())), [('objects',expected)])
        self.write(self.library, f'{workspace}/compact-cache.json', b'broken')
        self.assertEqual(list(storage.compact_candidates(self.c,time.time())), [('objects', None)])
        self.assertTrue(expected.is_file())

    def test_backup_preview_keeps_manual_recent_and_latest_backups(self):
        game = '0123456789ABCDEF'
        for i in range(13):
            backup = f'{i:032x}'
            reason = 'manual' if i == 0 else 'beforeVersionChange'
            created = time.time() - (20-i)*storage.DAY
            self.write(self.library, f'backups/{game}/{backup}/manifest.json', {
                'schema':1, 'id':backup, 'gameId':game, 'reason':reason, 'created':created, 'files':{}, 'directories':[],
            })
        paths = list(storage.backup_candidates(self.c,time.time()))
        self.assertEqual([path.name for _, path in paths], [f'{i:032x}' for i in (2,1)])
