"""Library-wide disk usage and a read-only cleanup preview."""
from collections import defaultdict
import ctypes
import fnmatch
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import sys
import time

from core import Failure

DAY = 86400
LOG_DAYS = 30
JOBS_KEPT = 200
QUIET_JOBS_KEPT = 5
BACKUPS_KEPT = 10
BACKUP_DAYS = 7
ENGINE_ID = re.compile(r'(bundled|external)-[a-f0-9]{64}')
GAME_ID = re.compile(r'[0-9a-fA-F]{16}')
OBJECT_NAME = re.compile(r'[0-9a-f]{64}\.(?:raw|zst)')
ATTR_CMNEXT_PRIVATESIZE = 0x8
ATTR_CMNEXT_CLONEID = 0x100
FSOPT_NOFOLLOW = 0x1
FSOPT_ATTR_CMN_EXTENDED = 0x20


class AttrList(ctypes.Structure):
    _fields_ = [('bitmapcount', ctypes.c_uint16), ('reserved', ctypes.c_uint16),
                *[(name, ctypes.c_uint32) for name in ('common', 'volume', 'directory', 'file', 'fork')]]


_getattrlist = ctypes.CDLL(None).getattrlist if sys.platform == 'darwin' else None
if _getattrlist is not None:
    _getattrlist.argtypes = (ctypes.c_char_p, ctypes.POINTER(AttrList), ctypes.c_void_p,
                             ctypes.c_size_t, ctypes.c_ulong)
    _getattrlist.restype = ctypes.c_int


def clone_info(path):
    """Private bytes and clone family on APFS, or None when unavailable."""
    if _getattrlist is None:
        return None
    attrs = AttrList(5, 0, 0, 0, 0, 0, ATTR_CMNEXT_PRIVATESIZE | ATTR_CMNEXT_CLONEID)
    buffer = ctypes.create_string_buffer(20)
    if _getattrlist(os.fsencode(path), ctypes.byref(attrs), buffer, len(buffer), FSOPT_NOFOLLOW | FSOPT_ATTR_CMN_EXTENDED):
        return None
    length, private, family = struct.unpack('=IQQ', buffer.raw)
    return (private, family) if length == len(buffer) else None


def files(c, paths, *, check_library=True):
    """Read file metadata without following aliases in managed subtrees."""
    pending = list(paths)
    while pending:
        c.check(check_library=check_library)
        path = pending.pop()
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISREG(info.st_mode):
            yield path, info
        elif stat.S_ISDIR(info.st_mode):
            with os.scandir(path) as children:
                pending.extend(Path(child.path) for child in children)


def directory(path):
    return not path.is_symlink() and path.is_dir()


def regular(path):
    return not path.is_symlink() and path.is_file()


def records(path, pattern='*'):
    if directory(path):
        return (child for child in path.iterdir() if fnmatch.fnmatchcase(child.name, pattern))
    return ()


def workspaces(game):
    for workspace in records(game):
        if not directory(workspace) or workspace.name == '.compact':
            continue
        yield workspace
        # Keep snapshots/objects referenced by older fork workspaces one level down.
        yield from (child for child in workspace.iterdir() if directory(child))


def metadata(path):
    if regular(path):
        try:
            value = json.loads(path.read_bytes())
            if isinstance(value, dict):
                return value
        except (OSError, ValueError):
            pass
    return {}


def library_online(c):
    try:
        c.check()
    except Failure:
        return False
    return c.library.is_dir()


def usage(c):
    library, private = c.library, c.private
    groups = {
        'runtimes': [library/'games'],
        'buildCache': [library/'cache'],
        'sources': [library/'sources'],
        'engines': [private/'engines'],
        'logs': [private/'logs', private/'jobs'],
        'backups': [library/'backups'],
        'other': [library/'saves', library/'benchmarks', library/'temp', library/'mappings',
                  private/'nas-code', private/'app-updates'],
    }
    inodes, shared, values = set(), {}, {}
    library_available = library_online(c)
    for kind, paths in groups.items():
        if not library_available and any(path.parent == library for path in paths):
            values[kind] = None
            continue
        # Stage each category's accounting so a failed scan does not skew later categories.
        seen = set()
        families = {}
        total = 0
        try:
            for path, info in files(c, paths, check_library=library_available):
                inode = (info.st_dev, info.st_ino)
                if inode in inodes or inode in seen:
                    continue
                seen.add(inode)
                allocated = info.st_blocks * 512
                clone = clone_info(path)
                if clone and clone[1]:
                    private_bytes, family = clone
                    key = (info.st_dev, family)
                    already_counted = families.get(key, shared.get(key, 0))
                    common = max(already_counted, allocated - private_bytes)
                    families[key] = common
                    total += private_bytes + common - already_counted
                else:
                    total += allocated
        except OSError:
            values[kind] = None
            continue
        values[kind] = total
        inodes.update(seen)
        shared.update(families)
    values['total'] = None if any(size is None for size in values.values()) else sum(values.values())
    try:
        values['free'] = shutil.disk_usage(library).free if library_available else None
    except OSError:
        values['free'] = None
    return values


def history_candidates(c, now, *, check_library=True):
    logs = c.private/'logs'
    for path in records(logs, '*'):
        c.check(check_library=check_library)
        if regular(path) and now - path.stat().st_mtime > LOG_DAYS * DAY:
            # Active game logs are append-only. Only offer their old rotated copy.
            if not (path.name.startswith('game-') and path.suffix == '.log'):
                yield 'logs', path
    finished = {'quiet': [], 'other': []}
    for path in records(c.private/'jobs', '*.json'):
        c.check(check_library=check_library)
        if path.name.startswith('queued-') or path == c.jobpath:
            continue
        job = metadata(path)
        ended = job.get('ended', job.get('started'))
        if (job.get('state') not in ('completed', 'failed', 'cancelled', 'interrupted')
                or type(ended) not in (int, float) or not math.isfinite(ended)):
            continue
        group = 'quiet' if job.get('operation') in ('catalog', 'preflight', 'storageReport') else 'other'
        finished[group].append((ended, path))
    for group, keep in (('quiet', QUIET_JOBS_KEPT), ('other', JOBS_KEPT)):
        for _, path in sorted(finished[group], reverse=True)[keep:]:
            yield 'jobs', path


def backup_candidates(c, now):
    from recovery import backup_manifest
    for game in records(c.library/'backups', '*'):
        if not GAME_ID.fullmatch(game.name) or not directory(game):
            continue
        backups = []
        for path in game.iterdir():
            c.check()
            if not re.fullmatch(r'[a-f0-9]{32}', path.name) or not directory(path):
                continue
            try:
                record = backup_manifest(path, game.name)
            except Failure:
                continue
            if record['reason'] == 'beforeVersionChange':
                backups.append((record['created'], path))
        for created, path in sorted(backups, reverse=True)[BACKUPS_KEPT:]:
            if now - created > BACKUP_DAYS * DAY:
                yield 'backups', path


def engine_candidates(c):
    from engine import inspect_source
    snapshots = c.private/'engines'
    if not directory(snapshots):
        return
    if not c.library.is_dir():
        yield 'engines', None
        return
    try:
        keep = {inspect_source(c)['fingerprint']}
    except Failure:
        # Without a known current reader, do not list any prepared engines.
        yield 'engines', None
        return
    for game in records(c.library/'cache', '*'):
        c.check()
        if not directory(game):
            continue
        for workspace in workspaces(game):
            c.check()
            engine = workspace/'engine'
            marker = engine/'.source-ready'
            if directory(engine) and regular(marker):
                keep.add(marker.read_text().strip())
    ready = []
    for path in snapshots.iterdir():
        c.check()
        if path.name in keep or not ENGINE_ID.fullmatch(path.name) or not directory(path):
            continue
        if regular(path/'ready.json'):
            ready.append((path.stat().st_mtime_ns, path))
    # Retain a previous ready engine for rollback.
    for _, path in sorted(ready, reverse=True)[1:]:
        yield 'engines', path


def compact_candidates(c, now):
    from compact_cache import MANIFEST, manifest
    for game in records(c.library/'cache', '*'):
        c.check()
        if not GAME_ID.fullmatch(game.name) or not directory(game):
            continue
        store = game/'.compact'/'objects'
        if not directory(store.parent) or not directory(store):
            continue
        keep = set()
        try:
            for workspace in workspaces(game):
                c.check()
                marker = workspace/MANIFEST
                if marker.exists() or marker.is_symlink():
                    for record in manifest(workspace)['files'].values():
                        keep.add(record['sha256'] + ('.raw' if record.get('codec') == 'raw' else '.zst'))
        except (Failure, OSError, ValueError):
            # A damaged manifest might still reference an object.
            yield 'objects', None
            continue
        for path in store.iterdir():
            c.check()
            if (OBJECT_NAME.fullmatch(path.name) and path.name not in keep and regular(path)
                    and now - path.stat().st_mtime > DAY):
                yield 'objects', path


def preview(c):
    now = time.time()
    totals = defaultdict(int)
    library_available = library_online(c)
    incomplete = not library_available
    groups = [history_candidates(c, now, check_library=library_available)]
    if library_available:
        groups.extend((backup_candidates(c, now), engine_candidates(c), compact_candidates(c, now)))
    for candidates in groups:
        try:
            for kind, candidate in candidates:
                if candidate is None:
                    incomplete = True
                    continue
                try:
                    for path, info in files(c, [candidate], check_library=library_available):
                        if info.st_nlink > 1:
                            continue
                        clone = clone_info(path)
                        totals[kind] += clone[0] if clone is not None else info.st_blocks * 512
                except OSError:
                    incomplete = True
        except OSError:
            incomplete = True
    return dict(totals=totals, bytes=sum(totals.values()), incomplete=incomplete)


def report(c):
    return dict(usage=usage(c), cleanup=preview(c))
