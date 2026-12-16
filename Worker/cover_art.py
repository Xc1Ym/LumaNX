"""Fetch missing eShop covers after the user enables downloads."""
from pathlib import Path
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.request

from core import Failure, atomic, contained, read

SIZE = 256
INDEX_URL = 'https://raw.githubusercontent.com/blawar/titledb/master/US.en.json'
IMAGE_HOSTS = ('img-eshop.cdn.nintendo.net',)
INDEX_DAYS = 30
MISS_DAYS = 7
MAX_INDEX = 400 << 20
MAX_IMAGE = 12 << 20
GAME_ID = r'[0-9A-F]{16}'
CUSTOM = 'cover-custom.jpg'
TIMEOUT = 60
DAY = 86400
USER_AGENT = 'LumaNX'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def download(url, limit):
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=TIMEOUT) as response:
        data = response.read(limit + 1)
    if len(data) > limit: raise ValueError('response too large')
    return data


def build_index(raw):
    ids = {}
    for entry in json.loads(raw).values():
        title, icon = entry.get('id'), entry.get('iconUrl')
        if isinstance(title, str) and allowed(icon):
            ids[title.upper()] = icon
    return dict(fetched=time.time(), ids=ids)


def index(c, refresh=False):
    path = c.private/'cover-art/index.json'
    current = read(path, None)
    if current and not refresh and time.time() - current.get('fetched', 0) < INDEX_DAYS * DAY: return current
    try: value = build_index(download(INDEX_URL, MAX_INDEX))
    except (AttributeError, OSError, ValueError):
        c.emit('message', 'Cover index download failed.')
        return current
    atomic(path, value)
    return value


def allowed(url):
    match = re.fullmatch(r'https://([^/:@]+)/[^\s]+', url) if isinstance(url, str) else None
    return bool(match) and match.group(1) in IMAGE_HOSTS


def find(idx, game):
    return idx.get('ids', {}).get((game.get('titleId') or game['id']).upper())


def sips(*args):
    return subprocess.run(['/usr/bin/sips', *args], capture_output=True, text=True, timeout=60)


def square(data, destination):
    """Centre-crop to a square, scale to SIZE and write a JPEG. False when the data isn't an image."""
    if not (data.startswith(b'\xff\xd8\xff') or data.startswith(b'\x89PNG\r\n\x1a\n')): return False
    with tempfile.TemporaryDirectory(prefix='.cover-') as directory:
        source = Path(directory)/'source'; target = Path(directory)/'cover.jpg'
        source.write_bytes(data)
        probe = sips('-g', 'pixelWidth', '-g', 'pixelHeight', str(source))
        sizes = dict(re.findall(r'pixel(Width|Height): (\d+)', probe.stdout))
        if probe.returncode or len(sizes) != 2: return False
        side = min(int(sizes['Width']), int(sizes['Height']))
        if side <= 0 or max(int(sizes['Width']), int(sizes['Height'])) > 4096: return False
        cropped = Path(directory)/'cropped'
        result = sips('-c', str(side), str(side), str(source), '--out', str(cropped))
        if not result.returncode:
            result = sips('-z', str(SIZE), str(SIZE), '-s', 'format', 'jpeg', '-s', 'formatOptions', '85',
                          str(cropped), '--out', str(target))
        if result.returncode or not target.is_file() or target.stat().st_size == 0: return False
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.cover-') as staged:
            staged.write(target.read_bytes())
            staged.flush()
            try:
                os.link(staged.name, destination)
            except FileExistsError:
                return False
    return True


def current(library, game):
    """The cover to show: the user's own image, else the package or downloaded artwork."""
    folder = library/'games'/game
    custom = folder/CUSTOM
    if custom.is_file() and not custom.is_symlink(): return custom
    cover = folder/'cover.jpg'
    return cover if cover.exists() else None


def missing(c, ids):
    wanted = set(ids)
    for game in c.catalog().get('games', []):
        title = game['id']
        if game.get('hidden') or title not in wanted or not re.fullmatch(GAME_ID, title):
            continue
        cover = c.library/'games'/title/'cover.jpg'
        if cover.parent.resolve() == cover.parent and not (cover.exists() or cover.is_symlink()):
            yield game, cover


def fetch(c):
    if c.r.get('enabled') is not True:
        return dict(fetched=[], missing=[])
    misses_path = c.private/'cover-art/misses.json'
    misses = read(misses_path, {})
    now = time.time()
    todo = [(g, p) for g, p in missing(c, c.r.get('ids', []))
            if now - misses.get(g['id'], 0) > MISS_DAYS * DAY]
    if not todo: return dict(fetched=[], missing=[])
    idx = index(c)
    if not idx: return dict(fetched=[], missing=[g['id'] for g, _ in todo], offline=True)
    fetched, absent = [], []
    for game, cover in todo:
        c.check()
        url = find(idx, game)
        try: ok = bool(url) and allowed(url) and square(download(url, MAX_IMAGE), cover)
        except (OSError, ValueError, subprocess.SubprocessError): ok = False
        if ok: fetched.append(game['id']); misses.pop(game['id'], None)
        else: absent.append(game['id']); misses[game['id']] = now
    atomic(misses_path, misses)
    return dict(fetched=fetched, missing=absent)


def replace(c):
    """Use an image the user chose (gameId, path) as the game's cover.

    It is stored beside cover.jpg, which imports and downloads keep managing."""
    game, path = c.game()['id'], Path(c.r.get('path') or '')
    if not re.fullmatch(GAME_ID, game): raise Failure('找不到此游戏。')
    if not path.is_file() or path.stat().st_size > MAX_IMAGE: raise Failure('请选择小于 12 MB 的图片文件。')
    cover = c.library/'games'/game/CUSTOM
    if contained(c.library, cover.parent) != cover.parent or cover.is_symlink(): raise Failure('找不到此游戏。')
    cover.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.cover-', dir=cover.parent) as directory:
        staged = Path(directory)/'cover.jpg'
        if not square(path.read_bytes(), staged): raise Failure('无法读取此图片。请选择 JPEG 或 PNG 文件。')
        # The library may have been unplugged or swapped while the image was converted.
        c.check()
        os.replace(staged, cover)
    return dict(fetched=[game])
