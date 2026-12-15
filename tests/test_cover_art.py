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
from core import Failure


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
        self.c = SimpleNamespace(library=self.library, r={},
                                 catalog=lambda: {'games': [{'id': self.GAME}]})

    def tearDown(self):
        self.tmp.cleanup()

    def choose(self, data, game=GAME):
        image = self.root/'chosen.png'
        image.write_bytes(data)
        self.c.r = {'gameId': game, 'path': str(image)}
        return cover_art.replace(self.c)

    def test_chosen_image_replaces_an_existing_cover_as_a_square_jpeg(self):
        cover = self.library/'games'/self.GAME/'cover.jpg'
        cover.parent.mkdir(parents=True)
        cover.write_bytes(b'old cover')
        self.assertEqual(self.choose(png(40, 20)), {'fetched': [self.GAME]})
        out = subprocess.run(['/usr/bin/sips', '-g', 'pixelWidth', '-g', 'pixelHeight', '-g', 'format', str(cover)],
                             capture_output=True, text=True).stdout
        self.assertEqual([line.split(': ')[1] for line in out.splitlines()[1:]], ['256', '256', 'jpeg'])
        self.assertEqual([p.name for p in cover.parent.iterdir()], ['cover.jpg'])

    def test_unreadable_image_keeps_the_existing_cover(self):
        cover = self.library/'games'/self.GAME/'cover.jpg'
        cover.parent.mkdir(parents=True)
        cover.write_bytes(b'old cover')
        with self.assertRaises(Failure):
            self.choose(b'not an image')
        self.assertEqual(cover.read_bytes(), b'old cover')
        self.assertEqual([p.name for p in cover.parent.iterdir()], ['cover.jpg'])

    def test_unknown_game_is_rejected(self):
        with self.assertRaises(Failure):
            self.choose(png(8, 8), game='0100BBBB00000000')
        self.assertFalse((self.library/'games').exists())

