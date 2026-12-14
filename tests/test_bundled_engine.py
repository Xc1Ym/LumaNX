"""Bundled source integrity, migration and offline reader preparation fixtures."""
import contextlib
import io
import json
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'Worker'))
sys.path.insert(0, str(ROOT/'scripts'))
from core import Context, Failure, digest
from bundled_engine import inventory, verify_bundle
import engine
from engine_fixture import make_engine
from bundle_engine import LOCKED_TOOLS, TOOL_LOCK, stage_signed_engine, verify_shader_tool_lock


class BundledEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.resources = self.root/'Moved 中文.app/Contents/Resources'
        self.source = make_engine(self.resources/'Engine/nxnative')
        (self.source/'LICENSE').write_text('Synthetic MIT license fixture')
        (self.source/'dm/host/controller_native.h').write_text('// synthetic controller contract')
        self.record = dict(schema=1, repository='https://github.com/seedds/nxnative.git', revision='1'*40, files=inventory(self.source))
        (self.source/'manifest.json').write_text(json.dumps(self.record))
        self.c = Context(dict(operation='prepareEngine', resources=str(self.resources), privateRoot=str(self.root/'private'), engineDir='/offline/legacy-engine'))

    def tearDown(self): self.tmp.cleanup()

    def reader(self):
        shipped = self.resources/'Engine/reader'; shipped.mkdir()
        (shipped/'nx_extract').write_text("#!/bin/sh\necho 'usage: nx_extract <prod.keys>'\n")
        (shipped/'nx_extract').chmod(0o755)
        (shipped/'LibHac-LICENSE.txt').write_text('fixture')
        (shipped/'manifest.json').write_text(json.dumps(dict(fingerprint=engine.inspect_source(self.c)['fingerprint'], files={p.name:digest(p) for p in shipped.iterdir()})))
        return shipped

    def test_bundled_engine_replaces_stale_preferences_and_tracks_content(self):
        self.assertEqual(self.c.engine, self.source.resolve())
        info = engine.inspect_source(self.c)
        self.assertTrue(info['fingerprint'].startswith('bundled-')); self.assertTrue(info['nativeControllers'])
        (self.source/'dm/host/front_mac.m').write_text('modified')
        with self.assertRaises(Failure): engine.inspect_source(self.c)

    def test_added_private_files_and_symlinks_are_rejected(self):
        for name in ('game.nsp', 'game.xcz', 'prod.keys', 'saves/slot.dat', 'cover.jpg'):
            p = self.source/name; p.parent.mkdir(exist_ok=True); p.write_text('fixture')
            with self.assertRaises(ValueError): verify_bundle(self.source)
            p.unlink()
        (self.source/'outside').symlink_to('/tmp')
        with self.assertRaises(ValueError): verify_bundle(self.source)

    def test_offline_reader_preparation_needs_no_sdk_and_preserves_bundle(self):
        self.reader(); before = inventory(self.source)
        with patch('engine.find_sdk', side_effect=AssertionError('SDK must not be used')), patch.object(self.c, 'run', side_effect=AssertionError('No compilation')), contextlib.redirect_stdout(io.StringIO()):
            result = engine.prepare(self.c)
        self.assertTrue((Path(result['path'])/'tools/nx_extract/nx_extract').is_file())
        self.assertEqual(inventory(self.source), before)
        self.assertEqual(engine.prepared_tools(self.c), Path(result['path']))

    def test_corrupt_or_stale_shipped_reader_fails_without_fallback(self):
        shipped = self.reader(); (shipped/'nx_extract').write_text('corrupt')
        with patch('engine.find_sdk', side_effect=AssertionError('No SDK fallback')), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(Failure): engine.prepare(self.c)
        self.assertFalse(list(self.c.private.glob('engines/.partial-*')))
        record = json.loads((shipped/'manifest.json').read_text()); record['fingerprint'] = 'old'
        (shipped/'manifest.json').write_text(json.dumps(record))
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(Failure): engine.prepare(self.c)

    def test_checked_in_engine_has_matching_manifest_and_licenses(self):
        record = verify_bundle(ROOT/'Engine/nxnative')
        self.assertGreater(len(record['files']), 1000)
        self.assertIn('dm/third_party/ryujinx/LICENSE.txt', record['files'])

    @unittest.skipUnless(sys.platform == 'darwin', 'Requires macOS code signing')
    def test_unsigned_native_tool_is_signed_only_in_build_copy(self):
        source=self.root/'fixture.c';source.write_text('int main(void) { return 0; }')
        tool=self.source/LOCKED_TOOLS['dmsh_xlate']
        subprocess.run(['xcrun','clang','-arch','arm64','-arch','x86_64',source,'-o',tool],check=True,capture_output=True)
        subprocess.run(['codesign','--remove-signature',tool],check=True,capture_output=True)
        cross=self.source/LOCKED_TOOLS['spirv-cross'];cross.parent.mkdir()
        cross.write_bytes(tool.read_bytes());cross.chmod(0o755)
        for unused in ('docs/guide.md', 'dm/host/tests/t_sample.c', 'dm/tools/nx_extract_bin/nx_extract', 'dm/games/0100000000010000/README.md'):
            p=self.source/unused;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('dev only')
        lock=self.source/TOOL_LOCK
        lock.write_text(f'# fixture\ndmsh_xlate\t{digest(tool)[:16]}\nspirv-cross\t{digest(cross)[:16]}\nmetal_macosx\tfixture\n')
        original_lock=lock.read_bytes()
        self.record['files']=inventory(self.source)
        (self.source/'manifest.json').write_text(json.dumps(self.record))
        original=tool.read_bytes();before=(self.source/'manifest.json').read_bytes()
        output=self.root/'signed/Engine/nxnative'
        stage_signed_engine(self.source,output)
        self.assertEqual(tool.read_bytes(),original)
        self.assertEqual((self.source/'manifest.json').read_bytes(),before)
        self.assertEqual(lock.read_bytes(),original_lock)
        for unused in ('docs/guide.md', 'dm/host/tests/t_sample.c', 'dm/tools/nx_extract_bin/nx_extract', 'dm/games/0100000000010000/README.md'):
            self.assertTrue((self.source/unused).is_file())
            self.assertFalse((output/unused).exists())
        verify_shader_tool_lock(output)
        self.assertIn('metal_macosx\tfixture\n',(output/TOOL_LOCK).read_text())
        record=verify_bundle(output);rel=LOCKED_TOOLS['dmsh_xlate']
        self.assertEqual(record['adHocSignedFiles'][rel],digest(tool))
        self.assertNotEqual(record['files'][rel],digest(tool))
        self.assertEqual(subprocess.check_output(['lipo','-archs',output/rel],text=True).strip(),'arm64')
        self.assertLess((output/rel).stat().st_size, len(original))
        subprocess.run(['codesign','--verify','--strict',output/rel],check=True,capture_output=True)
        subprocess.run([output/rel],check=True)
        moved=Context(dict(operation='prepareEngine',resources=str(output.parents[1]),privateRoot=str(self.root/'signed-private')))
        self.assertNotEqual(engine.inspect_source(moved)['fingerprint'],engine.inspect_source(self.c)['fingerprint'])
        (output/TOOL_LOCK).write_bytes(original_lock)
        with self.assertRaises(ValueError): verify_bundle(output)
        with self.assertRaises(ValueError): verify_shader_tool_lock(output)


if __name__ == '__main__': unittest.main()
