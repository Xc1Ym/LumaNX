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

from core import Failure, atomic, clone, contained, digest, read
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


def module_inventory(expected):
    # Fixup, gate and auxiliary files are part of the code input too.
    prefix = 'modules/'
    files = {name[len(prefix):]: item for name, item in expected['files'].items() if name.startswith(prefix)}
    directories = sorted(name[len(prefix):] for name in expected['directories'] if name.startswith(prefix))
    if 'modules' not in expected['directories'] or 'main.patched.bin' not in files or 'dmhost' not in expected['files']:
        raise Failure(CODE_ERROR)
    return {'files': files, 'directories': directories}


def verify_host(c, host, expected):
    try:
        mode = host.lstat().st_mode
        if (not stat.S_ISREG(mode) or not os.access(host, os.X_OK)
                or host.stat().st_size != expected['size']
                or digest(host, lambda *_: c.check()) != expected['sha256']):
            raise Failure(CODE_ERROR)
    except OSError as error:
        raise Failure(CODE_ERROR) from error


def verify_modules(c, modules, expected):
    try:
        actual = inventory(c, modules, lambda *_: c.check())
    except (Failure, OSError) as error:
        raise Failure(CODE_ERROR) from error
    if actual != expected:
        raise Failure(CODE_ERROR)


def copy_modules(c, source, destination, expected):
    """Validate the staged copy before the host can see its final path."""
    _space(destination.parent, expected)
    try:
        if source.is_symlink() or not source.is_dir():
            raise Failure(CODE_ERROR)
        for name in expected['directories']:
            path = source / name
            if path.is_symlink() or not path.is_dir():
                raise Failure(CODE_ERROR)
        for name, item in expected['files'].items():
            path = source / name
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size != item['size']:
                raise Failure(CODE_ERROR)
        _copy(c, source, destination, expected)
    except (Failure, OSError) as error:
        raise Failure(CODE_ERROR) from error
    verify_modules(c, destination, expected)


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


def install_code(c, code, host_source, modules_source, expected_host, expected_modules):
    code.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix='.code-', dir=code.parent) as scratch:
        stage = Path(scratch) / 'runtime'
        stage.mkdir(mode=0o700)
        host = stage / 'dmhost'
        try:
            info = host_source.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size != expected_host['size']:
                raise Failure(CODE_ERROR)
            clone(host_source, host, lambda *_: c.check())
            host.chmod(0o755)
        except OSError as error:
            raise Failure(CODE_ERROR) from error
        verify_host(c, host, expected_host)
        copy_modules(c, modules_source, stage / 'modules', expected_modules)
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


def finish_publish(c, catalog, candidates, installed, current, source):
    c.begin('Release local compiled game space', 4, 4)
    if current.is_symlink() and current.resolve() != source:
        raise Failure('The active runtime changed. The local runtime was kept.')
    authenticated_runtime(c.game()['nasRuntime'])
    managed_sources.remove_local_copies(c, catalog, candidates, installed)
    if current.is_symlink():
        current.unlink()
    if source.is_dir():
        shutil.rmtree(source)


def publish(c):
    from build import validate_runtime

    with c.lock('execution'), c.lock():
        catalog = c.catalog()
        game = next((row for row in catalog['games'] if row['id'] == c.r.get('gameId')), None)
        if game is None: raise Failure('游戏未登记在当前游戏库中。')
        local = game_root(c, 'games', game['id'])
        current = local / 'current'
        share = share_folder(c, c.r.get('archiveRoot'))
        include_sources = c.r.get('includeManagedSources') is True
        c.job.update(archiveRoot=str(share), includeManagedSources=include_sources)
        atomic(c.jobpath, c.job)
        prior = game.get('nasRuntime') or {}
        name = prior.get('localRelease')
        if isinstance(name, str) and name and Path(name).name == name and Path(prior['path']).parent.parent == share:
            pending = contained(local/'releases', local/'releases'/name)
            if pending.is_dir() and (not current.exists() and not current.is_symlink() or current.resolve() == pending):
                remote, _, _ = verified_nas_launch(c, game)
                candidates, installed = move_sources(c, game, share) if include_sources else ({},{})
                c.check()
                managed_sources.check_stamps(installed)
                c.save_catalog(catalog)
                finish_publish(c, catalog, candidates, installed, current, pending)
                return {'path': str(remote), 'savesKeptLocal': True}

        if not current.is_symlink() or not current.exists():
            raise Failure('Prepare a local runtime before publishing it to the NAS.')
        source = contained(local / 'releases', current.resolve(strict=True))
        validate_runtime(source)
        candidates, installed = move_sources(c, game, share) if include_sources else ({},{})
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
        entry = dict(id=identifier, path=str(remote), manifestHash=manifest_hash, localRelease=source.name,
                     version=manifest['version'], assetCompression=bool(manifest.get('assetCompression')),
                     inputConfig=manifest.get('inputConfig', True))
        if not manifest.get('artifacts'):
            entry['artifactInventory'] = expected
        published = published_inventory(entry, data, manifest)
        modules = module_inventory(published)
        if (published['files']['dmhost'] != expected['files']['dmhost']
                or modules != module_inventory(expected)):
            raise Failure(CODE_ERROR)
        _space(destination, expected)
        entry.update({key: manifest[key] for key in ('internalVersion', 'retailVersion', 'retailVersionSource', 'engine', 'offlineEngine') if key in manifest})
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
                if (inventory(c, staging, inventory_progress(c, expected), nas_inventory=expected) != expected
                        or inventory(c, source, inventory_progress(c, expected, offset=size)) != expected):
                    raise Failure('Runtime verification failed. The local runtime was kept.')
                install_code(c, code, source / 'dmhost', source / 'modules', published['files']['dmhost'], modules)
                installed_code = True
                staging.rename(remote)
                published_remote = True
            managed_sources.check_stamps(installed)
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
        finish_publish(c, catalog, candidates, installed, current, source)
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
        candidates, installed = move_sources(c, game, share)
        c.check()
        managed_sources.check_stamps(installed)
        c.save_catalog(catalog)
        managed_sources.remove_local_copies(c, catalog, candidates, installed)
        return {'path': str(share/'managed-sources'/game['id'])}


def launch_paths(c, game, current):
    """Return the asset root, host and module directory for a launch."""
    if current.exists() or not game.get('nasRuntime'):
        return current, current / 'dmhost', current / 'modules'
    return verified_nas_launch(c, game)


def verified_nas_launch(c, game):
    entry = game['nasRuntime']
    remote, data, manifest = authenticated_runtime(entry)
    if manifest.get('gameId') != game['id']:
        raise Failure('The playable NAS runtime belongs to another game.')
    if not (remote / 'shaders').is_dir() or not (
        (remote / 'romfs.img').is_file() or (remote / 'romfs').is_dir()
    ):
        raise Failure('The playable NAS runtime is incomplete. Publish the runtime again.')
    identifier = entry.get('id')
    if not valid_identifier(identifier):
        raise Failure(CODE_ERROR)
    local = game_root(c, 'games', game['id'])
    code = local_code(c, game['id'], identifier)
    host, modules = code / 'dmhost', code / 'modules'
    expected = published_inventory(entry, data, manifest)
    expected_modules = module_inventory(expected)
    if not code.exists():
        # Older publications kept only dmhost beside the runtime registration.
        old_hosts = local / 'nas-hosts'
        old_code = old_hosts / identifier
        old_host = old_code / 'dmhost'
        host_source = remote / 'dmhost'
        if not old_hosts.is_symlink() and not old_code.is_symlink() and old_host.is_file():
            host_source = old_host
        install_code(c, code, host_source, remote / 'modules', expected['files']['dmhost'], expected_modules)
    else:
        verify_host(c, host, expected['files']['dmhost'])
        verify_modules(c, modules, expected_modules)
    return remote, host, modules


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
        local = game_root(c, 'games', game['id'])
        current = local / 'current'
        if current.exists():
            validate_runtime(current)
            return {'path': str(current.resolve()), 'alreadyLocal': True}
        entry = game.get('nasRuntime')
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
