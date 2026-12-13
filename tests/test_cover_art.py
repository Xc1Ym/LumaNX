import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'Worker'))
import cover_art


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
