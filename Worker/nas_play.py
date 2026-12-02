"""Publish a verified playable runtime to a mounted share."""
from contextlib import suppress
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
import uuid

from core import Failure, atomic, clone, contained, read
from recovery import game_root, inventory
from runtime_archive import _copy, _space
import managed_sources


CODE_ERROR = 'The local NAS game code could not be verified. Publish the runtime again from a trusted local build.'


def published_inventory(entry, data, manifest):
    """Use the manifest pinned in the catalog, or its locally recorded legacy inventory."""
    try:
        if artifacts := manifest.get('artifacts'):
            expected = {
                'directories': artifacts['directories'],
                'files': {name: {'size': pair[0], 'sha256': pair[1]}
                          for name, pair in artifacts['files'].items()},
            }
            expected['files']['manifest.json'] = {'size': len(data), 'sha256': entry['manifestHash']}
        else:
            expected = entry['artifactInventory']
        files, directories = expected['files'], expected['directories']
        if not isinstance(files, dict) or not isinstance(directories, list):
            raise ValueError()
        for name in [*directories, *files]:
            path = PurePosixPath(name)
            if not name or name == '.' or path.is_absolute() or '..' in path.parts or path.as_posix() != name:
                raise ValueError()
        return expected
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as error:
        raise Failure('The playable NAS runtime has no valid verified file inventory.') from error


def code_inventory(expected, online_slot):
    # Fixups, module metadata, and the online runtime's trust configuration travel with the host.
    inventory_files = expected['files']
    files = {name: item for name, item in inventory_files.items() if name == 'dmhost' or name.startswith('modules/')}
    directories = [name for name in expected['directories'] if name == 'modules' or name.startswith('modules/')]
    if online_slot:
        from online import ROOTS
        files.update((name, item) for name, item in inventory_files.items()
                     if name in ('Info.plist', ROOTS) or name.startswith('online/'))
        directories.extend(name for name in expected['directories'] if name == 'online' or name.startswith('online/'))
        if 'Info.plist' not in files or 'online/routes.tsv' not in files:
            raise Failure(CODE_ERROR)
    if 'modules' not in directories or 'modules/main.patched.bin' not in files or 'dmhost' not in files:
        raise Failure(CODE_ERROR)
    return {'files': files, 'directories': sorted(directories)}


def verify_code(c, code, expected):
    try:
        actual = inventory(c, code, lambda *_: c.check())
    except (Failure, OSError) as error:
        raise Failure(CODE_ERROR) from error
    if actual != expected or not os.access(code / 'dmhost', os.X_OK):
        raise Failure(CODE_ERROR)


def valid_identifier(identifier):
    return isinstance(identifier, str) and re.fullmatch(r'[0-9a-f]{32}', identifier) is not None


def local_code(c, game_id, identifier):
    # Use the app's local data directory even if the selected library is on SMB.
    root = c.private / 'nas-code'
    game = root / game_id
    code = game / identifier
    if any(path.is_symlink() for path in (root, game, code)):
        raise Failure(CODE_ERROR)
    return code


def install_code(c, code, source, expected, legacy_host=None):
    code.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _space(code.parent, expected)
    with tempfile.TemporaryDirectory(prefix='.code-', dir=code.parent) as scratch:
        stage = Path(scratch) / 'runtime'
        stage.mkdir(mode=0o700)
        try:
            for name in expected['directories']:
                path = source / name
                if path.is_symlink() or not path.is_dir():
                    raise Failure(CODE_ERROR)
                (stage / name).mkdir(parents=True, exist_ok=True, mode=0o700)
            for name, item in expected['files'].items():
                c.check()
                path = legacy_host if name == 'dmhost' and legacy_host is not None else source / name
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_size != item['size']:
                    raise Failure(CODE_ERROR)
                clone(path, stage / name, lambda *_: c.check())
            (stage / 'dmhost').chmod(0o755)
        except OSError as error:
            raise Failure(CODE_ERROR) from error
        verify_code(c, stage, expected)
        c.check()
        stage.rename(code)


def inventory_progress(c, expected=None, offset=0):
    """Report a stage-wide checksum total instead of resetting for each file."""
    done = 0
    positions = {}
    total = None if expected is None else 2 * sum(item['size'] for item in expected['files'].values())

    def report(path, count):
        nonlocal done
        done += count - positions.get(path, 0)
        positions[path] = count
        completed = offset + done
        c.progress(min(completed, total - 1) if total else completed, total)

    return report

def share_folder(c, chosen):
    if not isinstance(chosen, str) or not chosen:
        raise Failure('Choose a mounted NAS folder.')
    share = Path(chosen).expanduser()
    if share.is_symlink() or not share.is_dir():
        raise Failure('Choose a mounted NAS folder.')
    share = share.resolve(strict=True)
    library = c.library.resolve()
    if library == share or library in share.parents or share in library.parents:
        raise Failure('Choose a NAS folder outside the local LumaNX library.')
    return share


def slot_root(c, game_id, entry=None):
    """Local folder for a game's build slot.

    The offline slot is the game folder. A NAS entry recorded with `slot` came from
    the shared online build, which also plays offline (see build.launch).
    """
    local = game_root(c, 'games', game_id)
    slot = (entry or {}).get('slot')
    if slot is None:
        return local
    from online import SHARED
    if slot != SHARED or (local / slot).is_symlink():
        raise Failure('The playable NAS runtime record is invalid. Publish the runtime again.')
    return local / slot


def publishable_slot(c, game_id):
    """The build to move: the local offline build, else the game's one online build."""
    local = game_root(c, 'games', game_id)
    if (local / 'current').is_symlink() and (local / 'current').exists():
        return local, None
    from online import SHARED, offline_runtime
    if offline_runtime(c, game_id) and not (local / SHARED).is_symlink():
        return local / SHARED, SHARED
    return local, None


def finish_publish(c, catalog, candidates, current, source):
    c.begin('Release local compiled game space', 4, 4)
    managed_sources.remove_local_copies(c, catalog, candidates)
    if current.is_symlink():
        if current.resolve() != source:
            raise Failure('The active runtime changed. The local runtime was kept.')
        current.unlink()
    if source.is_dir():
        shutil.rmtree(source)


def publish(c):
    from build import validate_runtime

    with c.lock('execution'), c.lock():
        catalog = c.catalog()
        game = next((row for row in catalog['games'] if row['id'] == c.r.get('gameId')), None)
        if game is None: raise Failure('游戏未登记在当前游戏库中。')
        share = share_folder(c, c.r.get('archiveRoot'))
        include_sources = c.r.get('includeManagedSources') is True

        c.job['archiveRoot'] = str(share)
        c.job['includeManagedSources'] = include_sources
        atomic(c.jobpath, c.job)
        prior = game.get('nasRuntime', {})
        old_release = prior.get('localRelease')
        local, slot = publishable_slot(c, game['id'])
        if (old_release and Path(old_release).name == old_release
                and Path(prior['path']).parent.parent == share and slot_root(c, game['id'], prior) == local):
            # An interrupted publish finishes in the slot it started from.
            prior_local = slot_root(c, game['id'], prior)
            prior_current = prior_local / 'current'
            pending = contained(prior_local/'releases', prior_local/'releases'/old_release)
            if (not prior_current.exists() and not prior_current.is_symlink()) or prior_current.resolve() == pending:
                remote, data, manifest = authenticated_runtime(prior)
                prepare_local_code(c, game['id'], prior, remote, data, manifest)
                candidates = move_sources(c, game, share) if include_sources else {}
                c.check()
                c.save_catalog(catalog)
                finish_publish(c, catalog, candidates, prior_current, pending)
                return {'path': str(remote), 'savesKeptLocal': True}
        current = local / 'current'
        if not current.is_symlink() or not current.exists():
            raise Failure('Prepare a local runtime before publishing it to the NAS.')
        source = contained(local / 'releases', current.resolve(strict=True))
        validate_runtime(source)
        candidates = move_sources(c, game, share) if include_sources else {}
        identifier = uuid.uuid4().hex
        destination = share / game['id']
        if destination.is_symlink():
            raise Failure('The NAS game folder must not be a symbolic link.')
        destination.mkdir(exist_ok=True)
        remote = destination / identifier
        code = local_code(c, game['id'], identifier)
        c.begin('Inspect local runtime for NAS play', 1, 4)
        expected = inventory(c, source, inventory_progress(c))
        data = (source / 'manifest.json').read_bytes()
        manifest_hash = expected['files']['manifest.json']['sha256']
        if hashlib.sha256(data).hexdigest() != manifest_hash:
            raise Failure('Runtime verification failed. The local runtime was kept.')
        manifest = json.loads(data)
        entry = dict(id=identifier, path=str(remote), localRelease=source.name, manifestHash=manifest_hash,
                     version=manifest['version'], assetCompression=bool(manifest.get('assetCompression')),
                     inputConfig=manifest.get('inputConfig', True))
        if not manifest.get('artifacts'):
            entry['artifactInventory'] = expected
        published_code = code_inventory(published_inventory(entry, data, manifest), slot is not None)
        if published_code != code_inventory(expected, slot is not None):
            raise Failure(CODE_ERROR)
        _space(destination, expected)
        entry.update({key: manifest[key] for key in ('internalVersion', 'retailVersion', 'retailVersionSource',
                                                     'nextendoEngineVersion', 'engine', 'offlineEngine') if key in manifest})
        if slot:
            entry['slot'] = slot
        previous = prior.get('id')
        game['nasRuntime'] = entry
        installed_code = published_remote = False
        try:
            with tempfile.TemporaryDirectory(prefix='.publishing-', dir=destination) as scratch:
                staging = Path(scratch) / 'runtime'
                c.begin('Copy playable runtime to NAS', 2, 4)
                _copy(c, source, staging, expected)
                c.begin('Verify playable NAS runtime', 3, 4)
                size = sum(item['size'] for item in expected['files'].values())
                if (inventory(c, staging, inventory_progress(c, expected)) != expected
                        or inventory(c, source, inventory_progress(c, expected, offset=size)) != expected):
                    raise Failure('Runtime verification failed. The local runtime was kept.')
                install_code(c, code, source, published_code)
                installed_code = True
                staging.rename(remote)
                published_remote = True
            c.check()
            c.save_catalog(catalog)
        except Exception:
            if installed_code:
                shutil.rmtree(code, ignore_errors=True)
            if published_remote:
                shutil.rmtree(remote, ignore_errors=True)
            raise

        if valid_identifier(previous) and previous != identifier:
            # NAS archives are user data. Only retire the superseded local cache.
            with suppress(Failure, OSError):
                shutil.rmtree(local_code(c, game['id'], previous))
        finish_publish(c, catalog, candidates, current, source)
        return {'path': str(remote), 'savesKeptLocal': True}


def move_sources(c, game, share):
    c.begin('Copy and verify managed sources on the NAS')
    return managed_sources.publish(c, game, share)


def publish_sources(c):
    with c.lock('execution'), c.lock():
        catalog = c.catalog()
        game = next((row for row in catalog['games'] if row['id'] == c.r.get('gameId')), None)
        if not game or not game.get('nasRuntime'):
            raise Failure('Move the playable runtime to the NAS first.')
        remote, _, manifest = authenticated_runtime(game['nasRuntime'])
        if manifest.get('gameId') != game['id']:
            raise Failure('The playable NAS runtime belongs to another game.')
        share = share_folder(c, str(remote.parent.parent))
        candidates = move_sources(c, game, share)
        c.check()
        c.save_catalog(catalog)
        managed_sources.remove_local_copies(c, catalog, candidates)
        return {'path': str(share/'managed-sources'/game['id'])}


def launch_paths(c, game, current):
    """Return the asset root, host and module directory for a launch."""
    if current.exists() or not game.get('nasRuntime'):
        return current, current / 'dmhost', current / 'modules'
    entry = game['nasRuntime']
    remote, data, manifest = authenticated_runtime(entry)
    if manifest.get('gameId') != game['id']:
        raise Failure('The playable NAS runtime belongs to another game.')
    if not (remote / 'shaders').is_dir() or not (
        (remote / 'romfs.img').is_file() or (remote / 'romfs').is_dir()
    ):
        raise Failure('The playable NAS runtime is incomplete. Publish the runtime again.')
    code = prepare_local_code(c, game['id'], entry, remote, data, manifest)
    return remote, code / 'dmhost', code / 'modules'


def prepare_local_code(c, game_id, entry, remote, data, manifest):
    if manifest.get('gameId') != game_id:
        raise Failure('The playable NAS runtime belongs to another game.')
    identifier = entry.get('id')
    if not valid_identifier(identifier):
        raise Failure(CODE_ERROR)
    local = slot_root(c, game_id, entry)
    code = local_code(c, game_id, identifier)
    expected = code_inventory(published_inventory(entry, data, manifest), entry.get('slot') is not None)
    if not code.exists():
        # Older publications kept only dmhost beside the runtime registration.
        old_hosts = local / 'nas-hosts'
        old_code = old_hosts / identifier
        old_host = old_code / 'dmhost'
        legacy_host = None
        if not old_hosts.is_symlink() and not old_code.is_symlink() and old_host.is_file():
            legacy_host = old_host
        install_code(c, code, remote, expected, legacy_host)
    else:
        verify_code(c, code, expected)
    return code


def authenticated_runtime(entry):
    remote = Path(entry['path'])
    manifest = remote / 'manifest.json'
    if not manifest.is_file() or remote.is_symlink() or manifest.is_symlink():
        raise Failure('The playable NAS runtime is offline. Reconnect the share and retry.')
    data = manifest.read_bytes()
    if hashlib.sha256(data).hexdigest() != entry['manifestHash']:
        raise Failure('The playable NAS runtime manifest changed. Publish the runtime again.')
    return remote, data, json.loads(data)


def restore_local(c):
    from build import validate_runtime

    with c.lock('execution'), c.lock():
        game = c.game()
        entry = game.get('nasRuntime')
        # An online build comes back into the online slot, where it plays in both modes.
        local = slot_root(c, game['id'], entry)
        current = local / 'current'
        if current.exists():
            validate_runtime(current)
            return {'path': str(current.resolve()), 'alreadyLocal': True}
        if not entry:
            raise Failure('No playable NAS runtime is registered for this game.')
        source, data, manifest = authenticated_runtime(entry)
        if manifest.get('gameId') != game['id']:
            raise Failure('The playable NAS runtime belongs to another game.')
        expected = published_inventory(entry, data, manifest)
        for directory in expected['directories']:
            if (source / directory).is_symlink():
                raise Failure('The playable NAS runtime inventory is invalid.')
        releases = local / 'releases'
        if releases.is_symlink():
            raise Failure('The local release folder must not be a symbolic link.')
        releases.mkdir(exist_ok=True)
        _space(releases, expected)
        with tempfile.TemporaryDirectory(prefix='.nas-local-', dir=releases) as scratch:
            stage = Path(scratch) / 'runtime'
            c.begin('Copy playable runtime back to Mac', 1, 2)
            _copy(c, source, stage, expected)
            c.begin('Verify local playable runtime', 2, 2)
            if inventory(c, stage, inventory_progress(c)) != expected:
                raise Failure('The restored copy failed verification. The NAS archive and saves were kept.')
            (stage / 'dmhost').chmod(0o755)
            validate_runtime(stage)
            c.check()
            final = releases / ('nas-local-' + uuid.uuid4().hex)
            stage.rename(final)
            link = local / ('current.nas-local-' + uuid.uuid4().hex)
            try:
                link.symlink_to(final.relative_to(local), target_is_directory=True)
                os.replace(link, current)
            finally:
                link.unlink(missing_ok=True)
        return {'path': str(final), 'nasCopyKept': True}
