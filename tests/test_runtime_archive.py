"""Synthetic compiled payloads only; no games, keys, external drives or NAS IO."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'Worker'))
from core import Context, Failure, Cancelled, atomic
import library
import runtime_archive

GAME='040074A01BF12000'
OFFLINE_ENGINE=dict(revision='a'*40, launcherVersion='0.4.7', launcherBuild='31')


class RuntimeArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.library=self.root/'local';self.library.mkdir()
        self.archive=self.root/'nas-simulation'
        self.c=Context(dict(operation='archiveGame',privateRoot=str(self.root/'private'),library=str(self.library),gameId=GAME,archiveRoot=str(self.archive)))
        self.c.save_catalog(dict(schema=1,games=[dict(id=GAME,name='Synthetic game',sourceKind='nup',display='v458752',packages=[],hidden=False)]))
        self.local=self.library/'games'/GAME;runtime=self.local/'releases'/'fixture';runtime.mkdir(parents=True)
        (self.local/'current').symlink_to('releases/fixture',target_is_directory=True)
        for folder in ['romfs','modules','shaders','profile']:(runtime/folder).mkdir()
        (runtime/'dmhost').write_bytes(b'synthetic host');(runtime/'dmhost').chmod(0o755)
        (runtime/'romfs/assets').write_bytes(b'A'*100000)
        for ext in ('patched.bin','fixups.tsv','gates.tsv'):(runtime/'modules'/('main.'+ext)).write_bytes(b'synthetic module')
        shaders=runtime/'shaders/b-abc';shaders.mkdir()
        (shaders/'key_b.json').write_text(json.dumps(dict(chain='abc')))
        (shaders/'key_b.metallib').write_bytes(b'synthetic shader')
        (shaders/'key_b.metal').write_bytes(b'generated source'*10000)
        (runtime/'shaders/cas-abc.db').write_bytes(b'build cache'*10000)
        atomic(runtime/'manifest.json',dict(schema=1,gameId=GAME,chain='abc',graphics='nvn',version='v458752',internalVersion='v458752',retailVersion='3.2.0',preparationMode='registered',
                                                 engine='bundled-fixture',offlineEngine=OFFLINE_ENGINE))
        saves=self.library/'saves'/GAME;saves.mkdir(parents=True);(saves/'save.dat').write_bytes(b'keep my save')
        self.runtime=runtime

    def tearDown(self):self.tmp.cleanup()
    def quiet(self,fn,*args):
        with contextlib.redirect_stdout(io.StringIO()):return fn(*args)
    def saved(self):return (self.library/'saves'/GAME/'save.dat').read_bytes()

    def test_publish_nas_launch_uses_verified_local_code_and_remote_assets(self):
        import nas_play
        import performance
        self.archive.mkdir()
        published = self.quiet(nas_play.publish, self.c)
        remote = Path(published['path'])
        self.assertFalse((self.local / 'current').exists())
        self.assertEqual(self.saved(), b'keep my save')
        self.assertTrue((remote / 'romfs/assets').is_file())
        self.assertFalse((remote / 'runtime.zip').exists())
        self.assertEqual(self.c.game()['nasRuntime']['offlineEngine'], OFFLINE_ENGINE)
        (remote / 'modules/main.patched.bin').write_bytes(b'replaced! module')
        (remote / 'dmhost').write_bytes(b'replaced! host')
        self.c.r['recordPerformance'] = True
        captured = {}

        def run(args, log, env, **kwargs):
            captured.update(host=args[0], modules=args[1], env=env)

        with patch('toolchain.require_launch_environment'), patch.object(self.c, 'run', side_effect=run):
            result = self.quiet(performance.launch, self.c)
        self.assertTrue(captured['host'].is_relative_to(self.c.private))
        self.assertEqual(captured['host'].read_bytes(), b'synthetic host')
        self.assertEqual(captured['modules'], captured['host'].parent / 'modules')
        self.assertEqual((captured['modules'] / 'main.patched.bin').read_bytes(), b'synthetic module')
        self.assertEqual((captured['modules'] / 'main.fixups.tsv').read_bytes(), b'synthetic module')
        self.assertEqual(captured['env']['DM_ROMFS'], str(remote / 'romfs'))
        self.assertEqual(captured['env']['DM_SAVE'], str(self.library.resolve() / 'saves' / GAME))
        self.assertEqual(captured['env']['DM_MSL_DIR'], str(remote / 'shaders'))
        report = json.loads((Path(result['performanceSession']) / 'session.json').read_text())
        self.assertEqual(report['gameVersion'], 'v458752')
        self.assertEqual(report['assetLocation'], str(remote / 'romfs'))
        remote.rename(remote.with_name('offline'))
        with self.assertRaisesRegex(Failure, 'offline'):
            nas_play.launch_paths(self.c, self.c.game(), self.local / 'current')
        new_release = self.local / 'releases' / 'new-local-build'
        new_release.mkdir()
        current = self.local / 'current'
        current.symlink_to(new_release.relative_to(self.local), target_is_directory=True)
        self.assertEqual(nas_play.launch_paths(self.c, self.c.game(), current),
                         (current, current / 'dmhost', current / 'modules'))

    def test_interrupted_nas_publish_protects_its_local_runtime_on_rebuild(self):
        import nas_play
        import recovery
        import shutil
        self.archive.mkdir()
        current = self.local/'current'
        old = self.runtime.resolve().with_name('a'*24 + '-1')
        self.runtime.rename(old)
        current.unlink()
        current.symlink_to(old.relative_to(self.local.resolve()))
        manifest = json.loads((old/'manifest.json').read_text())
        atomic(old/'manifest.json', dict(manifest, created=1))
        rmtree = shutil.rmtree

        def interrupt(path, *args, **kwargs):
            if Path(path) == old:
                raise OSError('interrupted after NAS registration')
            return rmtree(path, *args, **kwargs)

        with patch.object(nas_play.shutil, 'rmtree', side_effect=interrupt):
            with self.assertRaisesRegex(OSError, 'interrupted after NAS registration'):
                self.quiet(nas_play.publish, self.c)
        self.assertFalse(current.is_symlink())
        self.assertEqual(self.c.game()['nasRuntime']['localRelease'], old.name)
        installed = old.with_name('b'*24 + '-2')
        installed.mkdir()
        atomic(installed/'manifest.json', dict(manifest, created=2))
        current.symlink_to(installed.relative_to(self.local.resolve()))
        self.assertEqual(recovery.prune_old_releases(self.c, GAME, installed), 0)
        self.assertTrue(old.is_dir())
        # Publications from older app versions have only the manifest digest.
        catalog = self.c.catalog()
        del catalog['games'][0]['nasRuntime']['localRelease']
        self.c.save_catalog(catalog)
        self.assertEqual(recovery.prune_old_releases(self.c, GAME, installed), 0)
        self.assertTrue(old.is_dir())

    def test_legacy_nas_launch_stages_modules_only_after_verification(self):
        import build
        import nas_play
        from incremental import runtime_inventory

        manifest_path = self.runtime / 'manifest.json'
        manifest = json.loads(manifest_path.read_text())
        manifest['artifacts'] = runtime_inventory(self.c, self.runtime)
        atomic(manifest_path, manifest)
        self.archive.mkdir()
        remote = Path(self.quiet(nas_play.publish, self.c)['path'])
        code = self.c.private / 'nas-code' / GAME / remote.name
        old_code = self.local / 'nas-hosts' / remote.name
        old_code.mkdir(parents=True)
        (code / 'dmhost').rename(old_code / 'dmhost')
        code.rename(self.root / 'unused-code')
        fixups = remote / 'modules/main.fixups.tsv'
        fixups.write_bytes(b'replaced! module')
        with patch('toolchain.require_launch_environment'), patch.object(self.c, 'run') as run:
            with self.assertRaisesRegex(Failure, 'game code could not be verified'):
                self.quiet(build.launch, self.c)
            run.assert_not_called()
            self.assertFalse(code.exists())
            fixups.write_bytes(b'synthetic module')
            self.quiet(build.launch, self.c)
            self.assertEqual(run.call_args.args[0], [code / 'dmhost', code / 'modules'])
            self.assertEqual((code / 'modules/main.fixups.tsv').read_bytes(), b'synthetic module')
            self.assertFalse((code / 'romfs').exists())
            self.assertFalse((code / 'shaders').exists())

    def test_nas_launch_refuses_modified_local_code(self):
        import build
        import nas_play

        self.archive.mkdir()
        remote = Path(self.quiet(nas_play.publish, self.c)['path'])
        code = self.c.private / 'nas-code' / GAME / remote.name
        for relative in ['dmhost', 'modules/main.gates.tsv']:
            with self.subTest(file=relative):
                path = code / relative
                original = path.read_bytes()
                path.write_bytes(b'X' * len(original))
                with patch('toolchain.require_launch_environment'), patch.object(self.c, 'run') as run:
                    with self.assertRaisesRegex(Failure, 'game code could not be verified'):
                        self.quiet(build.launch, self.c)
                    run.assert_not_called()
                path.write_bytes(original)

    def test_nas_publish_refuses_executable_bytes_that_disagree_with_manifest(self):
        import nas_play
        from incremental import runtime_inventory

        manifest_path = self.runtime / 'manifest.json'
        manifest = json.loads(manifest_path.read_text())
        manifest['artifacts'] = runtime_inventory(self.c, self.runtime)
        atomic(manifest_path, manifest)
        (self.runtime / 'modules/main.patched.bin').write_bytes(b'replaced! module')
        self.archive.mkdir()
        with self.assertRaisesRegex(Failure, 'game code could not be verified'):
            self.quiet(nas_play.publish, self.c)
        self.assertTrue((self.local / 'current').is_symlink())
        self.assertNotIn('nasRuntime', self.c.game())

    def test_failed_nas_publish_retains_active_game(self):
        import nas_play
        self.archive.mkdir()
        with patch('nas_play._copy', side_effect=OSError('SMB write failed')):
            with self.assertRaises(OSError):
                self.quiet(nas_play.publish, self.c)
        self.assertTrue((self.local / 'current/dmhost').is_file())
        self.assertNotIn('nasRuntime', self.c.game())
        self.assertEqual(self.saved(), b'keep my save')

    def test_republishing_retires_the_previous_local_code_after_registration(self):
        import nas_play
        self.archive.mkdir()
        first = Path(self.quiet(nas_play.publish, self.c)['path'])
        cached = self.c.private / 'nas-code' / GAME
        self.quiet(nas_play.restore_local, self.c)
        self.assertTrue((cached / first.name / 'dmhost').is_file())

        second = Path(self.quiet(nas_play.publish, self.c)['path'])
        self.assertNotEqual(second, first)
        self.assertEqual({item.name for item in cached.iterdir()}, {second.name})
        self.assertEqual(self.c.game()['nasRuntime']['id'], second.name)
        self.assertTrue(first.is_dir())
        self.assertTrue((cached / second.name / 'modules/main.patched.bin').is_file())

    def test_nas_catalog_failure_keeps_previous_registration_and_removes_staged_copies(self):
        import nas_play
        self.archive.mkdir()
        first = Path(self.quiet(nas_play.publish, self.c)['path'])
        self.quiet(nas_play.restore_local, self.c)
        cached = self.c.private / 'nas-code' / GAME
        with patch.object(self.c, 'save_catalog', side_effect=OSError('Catalog write failed')):
            with self.assertRaisesRegex(OSError, 'Catalog write failed'):
                self.quiet(nas_play.publish, self.c)
        self.assertEqual(self.c.game()['nasRuntime']['id'], first.name)
        self.assertEqual({item.name for item in cached.iterdir()}, {first.name})
        self.assertEqual(list(first.parent.iterdir()), [first])
        self.assertTrue((self.local / 'current/dmhost').is_file())

    def test_move_back_verifies_existing_nas_snapshot_before_local_activation(self):
        import nas_play
        from incremental import runtime_inventory

        manifest_path = self.runtime / 'manifest.json'
        manifest = json.loads(manifest_path.read_text())
        manifest['artifacts'] = runtime_inventory(self.c, self.runtime)
        atomic(manifest_path, manifest)
        self.archive.mkdir()
        published = self.quiet(nas_play.publish, self.c)
        remote = Path(published['path'])
        assets = remote / 'romfs/assets'
        original = assets.read_bytes()
        assets.write_bytes(b'Z' * len(original))
        with self.assertRaisesRegex(Failure, 'failed verification'):
            self.quiet(nas_play.restore_local, self.c)
        self.assertFalse((self.local / 'current').exists())
        self.assertEqual(self.saved(), b'keep my save')
        assets.write_bytes(original)
        result = self.quiet(nas_play.restore_local, self.c)
        self.assertTrue(result['nasCopyKept'])
        self.assertTrue(remote.is_dir())
        self.assertEqual((self.local / 'current/romfs/assets').read_bytes(), original)
        self.assertEqual(self.saved(), b'keep my save')

    def test_archive_restore_round_trip_without_sources_or_build_cache(self):
        result=self.quiet(runtime_archive.archive,self.c)
        entry=result['archive'];archived=Path(entry['path'])
        self.assertFalse((self.local/'current').exists());self.assertTrue(archived.is_dir())
        self.assertEqual(self.saved(),b'keep my save')
        self.assertTrue((archived/'runtime.zip').is_file())
        self.assertTrue(entry['compressed']);self.assertLess(entry['size'],entry['runtimeSize'])
        self.assertEqual(entry['offlineEngine'], OFFLINE_ENGINE)
        self.assertEqual((entry['retailVersion'], entry['internalVersion']), ('3.2.0', 'v458752'))
        self.assertEqual(self.c.catalog()['games'][0]['runtimeArchive']['path'],str(archived))
        restored=self.quiet(runtime_archive.restore,self.c)
        self.assertTrue((self.local/'current/dmhost').is_file());self.assertTrue(restored['archiveKept'])
        self.assertEqual(json.loads((self.local/'current/manifest.json').read_text())['offlineEngine'], OFFLINE_ENGINE)
        self.assertEqual(self.saved(),b'keep my save');self.assertTrue(archived.exists())
        self.assertFalse((self.local/'current/shaders/cas-abc.db').exists())
        import os
        self.assertTrue(os.access(self.local/'current/dmhost',os.X_OK))
        import runtime_payload
        view=runtime_payload.shader_tools().view(self.local/'current/shaders/b-abc')
        self.assertTrue((view/'key_b.metallib').is_file());self.assertFalse((view/'key_b.metal').exists())
        self.assertFalse((self.library/'sources').exists());self.assertFalse((self.library/'cache').exists())

    def test_failed_copy_keeps_local_game_and_saves(self):
        with patch.object(runtime_archive,'_zip',side_effect=OSError('simulated SMB failure')):
            with self.assertRaises(OSError):self.quiet(runtime_archive.archive,self.c)
        self.assertTrue((self.local/'current/dmhost').is_file());self.assertEqual(self.saved(),b'keep my save')
        self.assertNotIn('runtimeArchive',self.c.catalog()['games'][0])

    def test_cancellation_before_verified_copy_keeps_local_game(self):
        with patch.object(runtime_archive,'_zip',side_effect=Cancelled):
            with self.assertRaises(Cancelled):self.quiet(runtime_archive.archive,self.c)
        self.assertTrue((self.local/'current/dmhost').is_file());self.assertEqual(self.saved(),b'keep my save')

    def test_corrupt_archive_cannot_replace_local_game_or_saves(self):
        result=self.quiet(runtime_archive.archive,self.c)
        (Path(result['archive']['path'])/'runtime.zip').write_bytes(b'corrupted')
        with self.assertRaises(Failure):self.quiet(runtime_archive.restore,self.c)
        self.assertFalse((self.local/'current').exists());self.assertEqual(self.saved(),b'keep my save')

    def test_archive_manifest_is_pinned_in_local_catalog(self):
        result=self.quiet(runtime_archive.archive,self.c)
        manifest=Path(result['archive']['path'])/'manifest.json'
        manifest.write_text(manifest.read_text()+' ')
        with self.assertRaisesRegex(Failure,'manifest changed'):self.quiet(runtime_archive.restore,self.c)
        self.assertEqual(self.saved(),b'keep my save')

    def test_restore_uses_only_the_authenticated_manifest_read(self):
        entry = self.quiet(runtime_archive.archive, self.c)['archive']
        manifest_path = Path(entry['path']) / 'manifest.json'
        original_read = Path.read_bytes
        reads = []

        def replace_after_read(path):
            data = original_read(path)
            if path == manifest_path:
                reads.append(path)
                path.write_bytes(b'{}')
            return data

        with patch.object(Path, 'read_bytes', replace_after_read):
            self.quiet(runtime_archive.restore, self.c)
        self.assertEqual(reads, [manifest_path])
        self.assertTrue((self.local / 'current').exists())

    def test_requirements_distinguish_playing_from_rebuilding(self):
        profile=dict(id=GAME,name='Synthetic game',package='v458752',builds={'v458752':{'display':'2.0'}},compatibility='verified')
        self.c.engine=self.root/'engine'
        from incremental import pipeline_version
        manifest=json.loads((self.runtime/'manifest.json').read_text())
        manifest.update(engine='new-engine',pipeline=pipeline_version())
        atomic(self.runtime/'manifest.json',manifest)
        with patch('engine.inspect_source',return_value=dict(fingerprint='new-engine',derivedProfiles=False,inputConfig=False)),patch.object(library,'refresh_container_metadata'),patch.object(library,'profiles',return_value={GAME:profile}):
            game=self.quiet(library.catalog,self.c)['games'][0]
            self.assertTrue(game['ready']);self.assertEqual(game['missing'],[]);self.assertTrue(game['buildMissing'])
            self.assertFalse(game['needsPreparation'])
            self.quiet(runtime_archive.archive,self.c)
            game=self.quiet(library.catalog,self.c)['games'][0]
            self.assertFalse(game['ready']);self.assertTrue(game['archived']);self.assertEqual(game['missing'],[])
            self.assertTrue(game['buildMissing'])

    def test_catalog_keeps_offline_engine_status_after_moving_to_nas(self):
        import nas_play
        self.archive.mkdir()
        self.c.resource = self.root/'resources'
        self.c.engine = self.c.resource/'Engine/nxnative'
        self.c.engine.mkdir(parents=True)
        current='b'*40
        atomic(self.c.engine/'manifest.json', dict(revision=current))
        atomic(self.c.resource/'product.json', dict(version='0.4.7', build='32'))
        info=dict(fingerprint='bundled-new',derivedProfiles=False,inputConfig=False)
        with patch('engine.inspect_source',return_value=info),patch.object(library,'refresh_container_metadata'):
            local_status=self.quiet(library.catalog,self.c)['games'][0]['offlineEngineStatus']
            self.quiet(nas_play.publish,self.c)
            game=self.quiet(library.catalog,self.c)['games'][0]
        self.assertTrue(game['playingFromNAS'])
        self.assertEqual(game['offlineEngineStatus'],local_status)
        self.assertEqual(local_status,dict(builtRevision=OFFLINE_ENGINE['revision'],selectedRevision=current,change='update'))

    def test_library_cannot_be_its_own_archive_destination(self):
        self.c.r['archiveRoot']=str(self.library/'archive')
        with self.assertRaises(Failure):self.quiet(runtime_archive.archive,self.c)
        self.assertTrue((self.local/'current/dmhost').is_file())
