import pathlib
import sys
import tempfile
import unittest
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from package import audit
from product import PRODUCT
from verify_release import verify_icons, verify_source
from runtime_audit import check_load_paths, rpaths, verify_portable_runtime


class DistributionTests(unittest.TestCase):
    def test_runtime_audit_rejects_builder_dependencies_and_search_paths(self):
        good='binary:\n\t@loader_path/../lib/liblz4.dylib (compatibility version 1.0.0)\n\t/usr/lib/libSystem.B.dylib (compatibility version 1.0.0)'
        commands='cmd LC_RPATH\n cmdsize 48\n path @loader_path/../lib (offset 12)'
        check_load_paths('fixture',good,commands)
        check_load_paths('fixture',good+'\n/Users/builder/project/tool (architecture arm64):\n\t/usr/lib/libSystem.B.dylib (compatibility version 1.0.0)',commands)
        self.assertEqual(rpaths(commands),['@loader_path/../lib'])
        with self.assertRaisesRegex(RuntimeError,'dependency'):
            check_load_paths('fixture',good+'\n\t/opt/homebrew/lib/libbad.dylib (compatibility version 1.0.0)','')
        with self.assertRaisesRegex(RuntimeError,'search path'):
            check_load_paths('fixture',good,commands.replace('@loader_path/../lib','/Users/builder/project/lib'))

    def test_runtime_audit_rejects_external_symlinks(self):
        with tempfile.TemporaryDirectory() as directory:
            root=pathlib.Path(directory);(root/'tool').symlink_to('/usr/bin/true')
            with self.assertRaisesRegex(RuntimeError,'symlink'):verify_portable_runtime(root)

    def test_multi_resolution_icons(self):
        verify_icons()

    def test_release_audit_rejects_private_data_and_game_art(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            for name in ('prod.keys', 'game.nsp', 'game.xcz', 'game.nup', 'cache/shaders.metallib', 'saves/slot.dat', 'backups/title/snapshot/data/slot.dat', 'cover.png', 'Vendor/nxnative/source.c', 'Runtime/nx_extract/nx_extract.dll', 'tools/dmsh_xlate.dll', 'Runtime/NSC_BUILDER/ztools/squirrel.py', 'Runtime/nsz/module.py'):
                path = root/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(b'private-fixture')
                with self.assertRaises(RuntimeError, msg=name):
                    audit(root)
                path.unlink()
            (root/'LumaNX.icns').write_bytes(b'icon')
            self.assertEqual(len(audit(root)), 1)
            bundled=root/'Runtime/converter/NSC_BUILDER/ztools/squirrel.py'
            bundled.parent.mkdir(parents=True,exist_ok=True);bundled.write_text('original fixture')
            self.assertEqual(len(audit(root)),2)
            keys=bundled.with_name('keys.txt');keys.write_text('private key fixture')
            with self.assertRaisesRegex(RuntimeError,'keys'):audit(root)

    def test_source_audit_rejects_hidden_private_directories(self):
        with tempfile.TemporaryDirectory() as directory:
            for name in ('work/key.txt', 'Worker/backups/snapshot/data/slot.dat', 'Runtime/lib.txt', 'game.nsp', 'docs/game.NUP', '../outside.txt','docs/game.XCZ','Sources/NSC_BUILDER/squirrel.py','Sources/nsz/__init__.py'):
                archive = pathlib.Path(directory)/'test.zip'
                with zipfile.ZipFile(archive, 'w') as output:
                    for required in ('README.md','README.zh-CN.md','LICENSE','.github/workflows/ci.yml','Assets/LumaNX.ico'):
                        output.writestr(PRODUCT['name']+'/'+required,'fixture')
                    output.writestr(PRODUCT['name']+'/'+name, 'fixture')
                with self.assertRaises(AssertionError, msg=name):
                    verify_source(archive)


    def test_source_audit_rejects_unlisted_game_screenshot(self):
        with tempfile.TemporaryDirectory() as directory:
            archive=pathlib.Path(directory)/'test.zip'
            with zipfile.ZipFile(archive,'w') as output:
                for name in ('README.md','README.zh-CN.md','LICENSE','.github/workflows/ci.yml','Assets/LumaNX.ico'):
                    output.writestr(PRODUCT['name']+'/'+name,'fixture')
                output.writestr(PRODUCT['name']+'/docs/screenshots/game-cover.jpg','private artwork')
            with self.assertRaises(AssertionError): verify_source(archive)

if __name__ == '__main__':
    unittest.main()


class SwiftResourcePackagingTests(unittest.TestCase):
    def test_app_and_nextendo_contract_bundles_are_both_packaged(self):
        from package import copy_swift_resources
        with tempfile.TemporaryDirectory() as directory:
            root=pathlib.Path(directory);binaries=root/'bin';resources=root/'resources';resources.mkdir()
            for name in ('LumaNX_LumaNX.bundle','LumaNX_NextendoCore.bundle'):
                bundle=binaries/name;bundle.mkdir(parents=True)
                (bundle/'contract.json').write_text(name)
            copy_swift_resources(binaries,resources)
            for bundle in binaries.iterdir():
                self.assertEqual((resources/bundle.name/'contract.json').read_bytes(),(bundle/'contract.json').read_bytes())
