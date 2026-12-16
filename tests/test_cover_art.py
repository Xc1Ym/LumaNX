import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'Worker'))
import cover_art
from core import Context, Failure, atomic


def png(width, height):
    def chunk(kind, data):
        body = kind + data
        return struct.pack('>I', len(data)) + body + struct.pack('>I', zlib.crc32(body))
    rows = b''.join(b'\x00' + b'\x30\x90\xc0' * width for _ in range(height))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


class CoverArtTests(unittest.TestCase):
    def test_download_requires_explicit_opt_in(self):
        context = SimpleNamespace(r={'ids':['010015100B514000']})
        with patch.object(cover_art, 'download', side_effect=AssertionError('network access')):
            self.assertEqual(cover_art.fetch(context), {'fetched':[], 'missing':[]})

    def test_exact_nintendo_host_and_no_redirects(self):
        self.assertTrue(cover_art.allowed('https://img-eshop.cdn.nintendo.net/image.png'))
        self.assertFalse(cover_art.allowed('https://img-eshop.cdn.nintendo.net.example.net/image.png'))
        self.assertIsNone(cover_art.NoRedirect().redirect_request())

    def test_independent_install_uses_the_original_title_for_cover_lookup(self):
        game = {'id': 'FF0123456789ABCD', 'titleId': '010015100B514000'}
        index = {'ids': {'010015100B514000': 'cover.png'}}
        self.assertEqual(cover_art.find(index, game), 'cover.png')


@unittest.skipUnless(sys.platform == 'darwin', 'sips')
class ReplaceCoverTests(unittest.TestCase):
    GAME = '0100AAAA00000000'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='cover-replace-')
        self.root = Path(self.tmp.name).resolve()
        self.library = self.root/'library'
        self.c = Context(dict(operation='replaceCover', privateRoot=str(self.root/'private'),
                              library=str(self.library), resources=str(self.root/'resources'), libraryId='A'))
        self.library.mkdir(exist_ok=True)
        self.mount('A')
        self.c.save_catalog({'schema': 1, 'games': [{'id': self.GAME, 'packages': []}]})
        self.folder = self.library/'games'/self.GAME
        self.folder.mkdir(parents=True)
        self.cover = self.folder/'cover.jpg'
        self.cover.write_bytes(b'package artwork')
        self.custom = self.folder/cover_art.CUSTOM

    def tearDown(self):
        self.tmp.cleanup()

    def mount(self, identity):
        atomic(self.library/'.nsmac-library.json', {'schema': 1, 'id': identity})

    def choose(self, data, game=GAME):
        image = self.root/'chosen.png'
        image.write_bytes(data)
        self.c.r.update(gameId=game, path=str(image))
        return cover_art.replace(self.c)

    def assert_rejected(self, data=None, game=GAME):
        """The operation fails and leaves both the package artwork and the custom cover alone."""
        self.custom.write_bytes(b'earlier choice')
        with self.assertRaises(Failure):
            self.choose(png(8, 8) if data is None else data, game)
        self.assertEqual(self.cover.read_bytes(), b'package artwork')
        self.assertEqual(self.custom.read_bytes(), b'earlier choice')
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), [cover_art.CUSTOM, 'cover.jpg'])

    def test_chosen_image_is_stored_as_a_square_jpeg_and_preferred(self):
        self.assertEqual(cover_art.current(self.library, self.GAME), self.cover)
        self.assertEqual(self.choose(png(40, 20)), {'fetched': [self.GAME]})
        out = subprocess.run(['/usr/bin/sips', '-g', 'pixelWidth', '-g', 'pixelHeight', '-g', 'format', str(self.custom)],
                             capture_output=True, text=True).stdout
        self.assertEqual([line.split(': ')[1] for line in out.splitlines()[1:]], ['256', '256', 'jpeg'])
        self.assertEqual(cover_art.current(self.library, self.GAME), self.custom)
        self.assertEqual(self.cover.read_bytes(), b'package artwork')
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), [cover_art.CUSTOM, 'cover.jpg'])
        self.custom.write_bytes(b'earlier choice')
        self.choose(png(8, 8))
        self.assertNotEqual(self.custom.read_bytes(), b'earlier choice')

    def test_unreadable_image_keeps_the_existing_covers(self):
        self.assert_rejected(b'not an image')

    def test_unknown_game_is_rejected(self):
        self.assert_rejected(game='0100BBBB00000000')
        self.assertEqual([p.name for p in (self.library/'games').iterdir()], [self.GAME])

    def test_malformed_catalog_ids_cannot_write_outside_the_game_folder(self):
        outside = self.root/'outside'
        outside.mkdir()
        (outside/'cover.jpg').write_bytes(b'unrelated')
        for game in (str(outside), '../../outside', self.GAME.lower(), self.GAME+'/nested', ''):
            with self.subTest(game=game):
                self.c.save_catalog({'schema': 1, 'games': [{'id': game, 'packages': []}]})
                self.assert_rejected(game=game)
                self.assertEqual([p.name for p in outside.iterdir()], ['cover.jpg'])
                self.assertEqual((outside/'cover.jpg').read_bytes(), b'unrelated')

    def test_symlinked_game_folder_and_cover_are_rejected(self):
        outside = self.root/'outside'
        outside.mkdir()
        other = '0100BBBB00000000'
        self.c.save_catalog({'schema': 1, 'games': [{'id': self.GAME}, {'id': other}]})
        (self.library/'games'/other).symlink_to(outside, target_is_directory=True)
        self.assert_rejected(game=other)
        self.assertEqual(list(outside.iterdir()), [])
        target = outside/'target.jpg'
        target.write_bytes(b'unrelated')
        self.custom.unlink()
        self.custom.symlink_to(target)
        with self.assertRaises(Failure):
            self.choose(png(8, 8))
        self.assertEqual(target.read_bytes(), b'unrelated')

    def test_another_library_with_the_same_game_is_not_changed(self):
        self.mount('B')
        self.assert_rejected()

    def test_library_swapped_during_conversion_is_not_changed(self):
        square = cover_art.square
        def swap(data, destination):
            result = square(data, destination)
            self.mount('B')
            return result
        with patch.object(cover_art, 'square', side_effect=swap):
            self.assert_rejected()

