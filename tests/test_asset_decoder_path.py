import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from bundle_runtime import ensure_asset_decoder


class AssetDecoderTests(unittest.TestCase):
    def test_relocatable_alias(self):
        with tempfile.TemporaryDirectory() as tmp:
            libs = Path(tmp)
            target = libs / 'libzstd.1.6.0.dylib'
            target.touch()
            ensure_asset_decoder(libs)
            ensure_asset_decoder(libs)
            alias = libs / 'libzstd.1.dylib'
            self.assertEqual(alias.readlink(), Path(target.name))
            moved = libs / 'Relocated runtime'
            moved.mkdir()
            target.rename(moved / target.name)
            alias.rename(moved / alias.name)
            self.assertTrue((moved / alias.name).samefile(moved / target.name))

    def test_existing_abi_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            libs = Path(tmp)
            alias = libs / 'libzstd.1.dylib'
            alias.touch()
            ensure_asset_decoder(libs)
            self.assertFalse(alias.is_symlink())

    def test_reject_missing_ambiguous_and_external(self):
        with tempfile.TemporaryDirectory() as tmp:
            libs = Path(tmp)
            (libs / 'libzstd.2.0.0.dylib').touch()
            with self.assertRaises(RuntimeError):
                ensure_asset_decoder(libs)
            (libs / 'libzstd.1.7.0.dylib').touch()
            (libs / 'libzstd.1.dylib').symlink_to('/outside')
            with self.assertRaises(RuntimeError):
                ensure_asset_decoder(libs)
            (libs / 'libzstd.1.dylib').unlink()
            (libs / 'libzstd.1.6.0.dylib').touch()
            with self.assertRaises(RuntimeError):
                ensure_asset_decoder(libs)
