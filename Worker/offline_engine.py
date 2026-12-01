"""The provenance of a runtime prepared with the offline nxnative engine."""
import re

from core import read


def valid_revision(value):
    return value if isinstance(value, str) and re.fullmatch(r'[0-9a-f]{40}', value) else None


def release_order(engine):
    version = engine.get('launcherVersion')
    build = engine.get('launcherBuild')
    if not isinstance(version, str) or not re.fullmatch(r'[0-9]{1,9}(\.[0-9]{1,9}){2}', version):
        return None
    if not isinstance(build, str) or not re.fullmatch(r'[0-9]{1,9}', build):
        return None
    return tuple(map(int, version.split('.'))) + (int(build),)


def bundled_revision(c, inspected):
    """Call after inspect_source has validated the bundled engine."""
    resource = getattr(c, 'resource', None)
    if resource is None or c.engine != resource / 'Engine/nxnative':
        return {}
    record = read(c.engine / 'manifest.json', {})
    revision = valid_revision(record.get('revision'))
    if not revision:
        return {}
    result = {'revision': revision}
    if source_hash := inspected.get('sourceHash'):
        result['sourceHash'] = source_hash
    try:
        product = read(resource / 'product.json', {})
    except (OSError, ValueError):
        return result
    if not isinstance(product, dict):
        return result
    release = {'launcherVersion': product.get('version'), 'launcherBuild': product.get('build')}
    if release_order(release):
        result.update(release)
    return result


def release_highlight(notes, before, after):
    """Use a release-note bullet only for the exact revision range it documents."""
    link = f'https://github.com/seedds/nxnative/compare/{before}...{after}'
    for line in notes.splitlines():
        if line.startswith('- ') and line.endswith(f'({link})'):
            bullet = line[2:].rsplit(' [', 1)[0]
            return bullet.replace('**', '').replace('`', '').strip()
    return None


def runtime_status(runtime, selected, revision, notes=''):
    recorded = runtime.get('offlineEngine')
    recorded = recorded if isinstance(recorded, dict) else {}
    built = valid_revision(recorded.get('revision'))
    current = valid_revision(revision.get('revision'))
    same_engine = bool(selected and runtime.get('engine') == selected['fingerprint'])
    # Recover the exact revision for older manifests only when the engine fingerprint matches.
    if not built and same_engine:
        built = current
    status = {'builtRevision': built, 'selectedRevision': current}
    built_source, current_source = recorded.get('sourceHash'), revision.get('sourceHash')
    source_changed = built_source and current_source and built_source != current_source
    if current and built and (current != built or source_changed) and not same_engine:
        before, after = release_order(recorded), release_order(revision)
        # A different snapshot selected after a downgrade is not an update.
        status['change'] = 'update' if before and after and after > before else 'different'
        if current != built and (highlight := release_highlight(notes, built, current)):
            status['highlight'] = highlight
    return status
