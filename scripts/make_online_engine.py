#!/usr/bin/env python3
"""Make the online engine from its pinned nxnative snapshot and LumaNX's Nextendo patch.

The patch ports NX Port Studio's networking (MIT) and its stale float
storage fix. It changes nothing the shader chain covers, so every shader already built for
offline play stays valid; that is checked below. The engine starts from the same signed copy the
app bundles (bundle_engine.py): signing rewrites the translator tools' bytes, which the shader chain
fingerprints, so an engine made from the unsigned snapshot could not reuse the app's shaders.
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BASE, PATCH = ROOT/'Engine/nxnative', ROOT/'scripts/patches/nextendo/engine.patch'
BASE_REVISION = '73150dd93e3d3c8039a83c8ad83f5ceca2db0f05'
VERSION = ROOT/'scripts/patches/nextendo/version.json'
IDENTITY = 'nextendo-engine.json'   # beside dm/ in the made engine; outside the engine fingerprint (dm, scripts, LICENSE)


def identity():
    """The engine's version record. Every change to engine.patch needs a new version: the record names the
    exact patch it describes, so a patch without a version bump is refused here and in the tests."""
    import hashlib, json, re
    record = json.loads(VERSION.read_text())
    if not re.fullmatch(r'\d+\.\d+\.\d+', str(record.get('version', ''))):
        raise SystemExit('scripts/patches/nextendo/version.json needs a version like 1.0.0')
    if record.get('patchSHA256') != hashlib.sha256(PATCH.read_bytes()).hexdigest():
        raise SystemExit('engine.patch changed: raise the version in scripts/patches/nextendo/version.json and update patchSHA256')
    return record


def chain(root):
    return subprocess.check_output([sys.executable, '-B', str(root/'dm/gfx/tools/dmsh_chain.py')], text=True).strip()


def make(target, profiles=(), *, base=BASE):
    if target.exists(): raise SystemExit(f'{target} already exists; choose a new folder')
    record = identity()
    import json
    try:
        revision = json.loads((base/'manifest.json').read_text()).get('revision')
    except (OSError, ValueError, AttributeError):
        revision = None
    if revision != BASE_REVISION:
        raise SystemExit(f'Nextendo engine {record["version"]} requires nxnative {BASE_REVISION}; pass its verified snapshot with --base.')
    partial = target.with_name(target.name + '.partial')
    shutil.rmtree(partial, ignore_errors=True)
    sys.path.insert(0, str(ROOT/'scripts'))
    from bundle_engine import stage_signed_engine
    stage_signed_engine(base, partial)
    offline = chain(partial)
    subprocess.run(['git', 'init', '-q'], cwd=partial, check=True)   # apply relative to this folder, not an enclosing checkout
    subprocess.run(['git', 'apply', '--whitespace=nowarn', str(PATCH)], cwd=partial, check=True)
    shutil.rmtree(partial/'.git')
    (partial/'manifest.json').unlink()   # the bundle's inventory no longer describes these files
    for profile in profiles:
        if not (profile/'game.tsv').is_file(): raise SystemExit(f'{profile} is not a game profile')
        shutil.copytree(profile, partial/'dm/games'/profile.name, dirs_exist_ok=True, ignore=shutil.ignore_patterns('c1_full.tsv', 'cb_extent.tsv', '__pycache__'))
    if chain(partial) != offline: raise SystemExit('The patch changed the shader chain; offline shaders would not be reusable')
    (partial/IDENTITY).write_text(json.dumps(record, indent=2) + '\n')
    partial.rename(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--base', type=Path, default=BASE, help='Verified nxnative snapshot for the pinned online engine')
    parser.add_argument('--profile', type=Path, action='append', default=[], help='a locally generated dm/games/<title id> folder to include')
    args = parser.parse_args()
    target = args.destination.expanduser().resolve()
    make(target, args.profile, base=args.base.expanduser().resolve())
    print(target)


if __name__ == '__main__': sys.exit(main())
