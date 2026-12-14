#!/usr/bin/env python3
"""Compile the bundled engine's metadata reader before packaging the app."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'Worker'))
from core import Context, digest
from engine import find_sdk, prepare
from bundled_engine import inventory, verify_bundle
from runtime_audit import check_load_paths, macho

TOOL_LOCK = 'dm/gfx/tools/dmsh_chain.lock'
LOCKED_TOOLS = {
    'dmsh_xlate': 'dm/gfx/tools/dmsh_xlate_bin/dmsh_xlate',
    'spirv-cross': 'dm/gfx/tools/spirv_cross_bin/spirv-cross',
}
STAGED_OMIT_TREES = (
    Path('docs'),
    Path('dm/gfx/tests'),
    Path('dm/gfx/tex/tests'),
    Path('dm/tools/tests'),
    Path('dm/host/tests'),
    Path('dm/tools/nx_extract_bin'),
)


def is_universal_macho(path):
    with path.open('rb') as stream:
        return stream.read(4) in (b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf')


def verify_native_binary(path):
    archs = subprocess.check_output(['lipo', '-archs', str(path)], text=True).strip()
    if archs != 'arm64':
        raise RuntimeError(f'Expected arm64-only binary in {path}: {archs}')
    dependencies = subprocess.check_output(['otool', '-L', str(path)], text=True)
    commands = subprocess.check_output(['otool', '-l', str(path)], text=True)
    check_load_paths(path, dependencies, commands)
    weak = [line for line in subprocess.check_output(['nm', '-m', '-u', str(path)], text=True).splitlines()
            if ' weak ' in f' {line} ']
    if weak:
        raise RuntimeError(f'Weak imports in {path} (build with Microsoft .NET SDK): ' + '; '.join(weak[:5]))


def locked_shader_hashes(root):
    lines = (root/TOOL_LOCK).read_text().splitlines()
    return dict(line.split('\t', 1) for line in lines if '\t' in line and not line.startswith('#'))


def verify_shader_tool_lock(root):
    hashes = locked_shader_hashes(root)
    for name, rel in LOCKED_TOOLS.items():
        if hashes.get(name) != digest(root/rel)[:16]:
            raise ValueError(f'{name} does not match the bundled shader tool lock')


def stage_signed_engine(source, output):
    """Compact, thin to arm64, and sign a build copy; the checked-in snapshot stays intact."""
    record = verify_bundle(source)
    if output.exists(): shutil.rmtree(output)
    shutil.copytree(source, output)
    changed = False
    for rel in STAGED_OMIT_TREES:
        target = output/rel
        if target.exists():
            shutil.rmtree(target) if target.is_dir() else target.unlink()
            changed = True
    games_dir = output/'dm/games'
    if games_dir.is_dir():
        for doc in games_dir.rglob('*.md'):
            doc.unlink()
            changed = True
    signed = {}
    for path in sorted(output.rglob('*')):
        if not path.is_file() or not macho(path): continue
        rel = path.relative_to(output).as_posix()
        thinned = False
        if is_universal_macho(path):
            subprocess.run(['lipo', str(path), '-thin', 'arm64', '-output', str(path)], check=True, capture_output=True)
            thinned = True
        check = subprocess.run(['codesign', '--verify', '--strict', path], capture_output=True)
        if not thinned and check.returncode == 0: continue
        # Seal thinned or unsigned binaries in this verified build copy before packaging.
        signed[rel] = record['files'][rel]
        subprocess.run(['codesign', '--force', '--sign', '-', path], check=True, capture_output=True)
        subprocess.run(['codesign', '--verify', '--strict', path], check=True, capture_output=True)
        verify_native_binary(path)
    if signed:
        affected = {name: rel for name, rel in LOCKED_TOOLS.items() if rel in signed}
        if affected:
            verify_shader_tool_lock(source)
            lock = output/TOOL_LOCK
            hashes = {name: digest(output/rel)[:16] for name, rel in affected.items()}
            lines = lock.read_text().splitlines(keepends=True)
            for index, line in enumerate(lines):
                name, _, _ = line.partition('\t')
                if name in hashes:
                    lines[index] = f'{name}\t{hashes[name]}\n'
            lock.write_text(''.join(lines))
            verify_shader_tool_lock(output)
        record['adHocSignedFiles'] = signed
        changed = True
    if changed:
        record['files'] = inventory(output)
        (output/'manifest.json').write_text(json.dumps(record, indent=2, sort_keys=True)+'\n')
    verify_bundle(output)


def main():
    resources = ROOT/'work/engine-resources'
    stage_signed_engine(ROOT/'Engine/nxnative', resources/'Engine/nxnative')
    c = Context(dict(operation='prepareEngine', resources=str(resources), privateRoot=str(ROOT/'work/engine-build')))
    if (ROOT/'work/Runtime/versions.json').is_file(): c.runtime = ROOT/'work/Runtime'
    result = prepare(c)
    source = Path(result['path'])/'tools/nx_extract'
    output = ROOT/'work/EngineReader'
    if output.exists(): shutil.rmtree(output)
    shutil.copytree(source, output)
    reader_bin = output/'nx_extract'
    if reader_bin.is_file() and macho(reader_bin):
        subprocess.run(['codesign', '--force', '--sign', '-', reader_bin], check=True, capture_output=True)
        subprocess.run(['codesign', '--verify', '--strict', reader_bin], check=True, capture_output=True)
        verify_native_binary(reader_bin)
    shutil.copy2(ROOT/'docs/licenses/LibHac-LICENSE.txt', output/'LibHac-LICENSE.txt')
    sdk, _ = find_sdk(c)
    if sdk is None: raise RuntimeError('Could not locate .NET SDK for license notices')
    dotnet_root = sdk.parent
    for src_name, dst_name in (('LICENSE.txt', 'dotnet-LICENSE.txt'), ('ThirdPartyNotices.txt', 'dotnet-ThirdPartyNotices.txt')):
        notice = dotnet_root/src_name
        if not notice.is_file(): raise RuntimeError(f'Missing .NET license notice: {notice}')
        shutil.copy2(notice, output/dst_name)
    (output/'manifest.json').write_text(json.dumps(dict(fingerprint=result['fingerprint'], files={p.name:digest(p) for p in output.iterdir() if p.is_file()}), indent=2)+'\n')
    print('Bundled reader:', output)


if __name__ == '__main__': main()
