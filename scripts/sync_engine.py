#!/usr/bin/env python3
"""Import a pinned public nxnative tree and reapply LumaNX patches."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'Worker'))
from bundled_engine import inventory, verify_bundle

UPSTREAM = 'https://github.com/seedds/nxnative.git'
OMIT_SUFFIXES = {'.jpg', '.jpeg', '.png', '.webp', '.pdb'}
# Binary parser fuzz inputs are not runtime sources. Keep the bundle's strict
# private/generated-asset checks intact for every other upstream path.
OMIT_TREES = (Path('dm/tools/fuzz/corpus'),)


def patch_controller(root):
    header = ROOT/'scripts/patches/controller_native.h'
    shutil.copy2(header, root/'dm/host/controller_native.h')
    for name, old in (
        ('dm/host/front_mac.m', 'K(g.buttonB, DM_BTN_A); K(g.buttonA, DM_BTN_B); K(g.buttonY, DM_BTN_X); K(g.buttonX, DM_BTN_Y);'),
        ('dm/ios/Sources/DmGamepad.m', 'K(g.buttonB, B_A); K(g.buttonA, B_B); K(g.buttonY, B_X); K(g.buttonX, B_Y);'),
    ):
        path = root/name
        text = path.read_text()
        legacy = old+'   // by position: right A, bottom B, top X, left Y'
        shared = 'uint64_t m = dm_pad_face(g);   // by position, a Nintendo pad by its labels'
        include = '#include "haptics_apple.h"'
        if text.count(include) != 1 or text.count(legacy) + text.count(shared) != 1:
            raise RuntimeError('Upstream controller interface changed: '+name)
        text = text.replace(include, include+'\n#include "controller_native.h"')
        text = text.replace(legacy, 'm |= luma_face_buttons(g);   // automatic Nintendo / Xbox / PS semantics')
        text = text.replace(shared, 'uint64_t m = luma_face_buttons(g);   // automatic Nintendo / Xbox / PS semantics')
        text = text.replace('// Controllers: buttons by position as on the iPhone (right A, bottom B, top X, left Y),', '// Controllers: automatic Nintendo / Xbox / PS face-button semantics,')
        text = text.replace('face buttons as on the iPhone, by position (right A, bottom B, top X, left Y) or on a Nintendo pad by its labels (pad_apple.h)', 'automatic Nintendo / Xbox / PS face-button semantics (controller_native.h)')
        text = text.replace('map by position: bottom = B, right = A, left = Y, top = X (same positions as on a Switch controller); a Nintendo pad maps by its labels (pad_apple.h).', 'use automatic Nintendo / Xbox / PS semantics (controller_native.h).')
        text = text.replace('map by position: bottom = B, right = A, left = Y, top = X (same positions as on a Switch controller).', 'use automatic Nintendo / Xbox / PS semantics (controller_native.h).')
        if old in text or 'dm_pad_face(g)' in text or text.count('luma_face_buttons(g)') != 1:
            raise RuntimeError('Controller patch did not apply cleanly: '+name)
        path.write_text(text)
    # Zero the entire Steam Controller state without a missing-field warning
    # from the input harness's -Werror build.
    hid = root/'dm/host/pad_hid_mac.h'
    if hid.is_file():
        text = hid.read_text()
        fixed = text.replace('(pad_steam){{0}}', '(pad_steam){0}')
        if fixed != text:
            hid.write_text(fixed)


def patch_fullscreen_observer(path):
    # The center retains the notification block. Capture the registration
    # center weakly in that block only, leaving finish/timeout cleanup intact.
    text = path.read_text()
    registration = r'^([ \t]*)enter_obs = \[nc addObserverForName:NSWindowDidEnterFullScreenNotification\b'
    matches = list(re.finditer(registration, text, re.MULTILINE))
    if not matches:
        return
    start = matches[0].start()
    callback, end, after = text[start:].partition('}];')
    remove = '[nc removeObserver:enter_obs]'
    if len(matches) != 1 or not end or callback.count(remove) > 1:
        raise RuntimeError('Upstream fullscreen observer interface changed: '+str(path))
    if remove not in callback:
        return  # Already fixed, or upstream no longer captures nc here.
    weak = matches[0][1] + '__weak NSNotificationCenter *weakCenter = nc;\n'
    fixed = callback.replace(remove, '[weakCenter removeObserver:enter_obs]')
    path.write_text(text[:start] + weak + fixed + end + after)


def patch_sdk_compatibility(root):
    patch_metalfx_compatibility(root)
    # Runtime availability does not make SDK 27 declarations visible to Xcode 26.
    path=root/'dm/ios/Sources/DmGamepad.m'
    text=path.read_text()
    if 'deviceMotionBody' not in text: return
    guard='#if defined(__IPHONE_OS_VERSION_MAX_ALLOWED) && __IPHONE_OS_VERSION_MAX_ALLOWED >= 270000'
    old='    if (@available(iOS 27.0, *)) { g_motion.deviceMotionBody = body; g_motion_body = YES; LOG("front end: the phone\'s motion comes in the pad view\'s frame (deviceMotionBody)"); }'
    guarded=guard+'\n'+old+'\n#else\n    (void)body;   // Older SDKs keep the hardware-frame orientation fallback.\n#endif'
    if guarded in text: return
    if text.count(old)!=1: raise RuntimeError('Upstream phone motion interface changed: '+str(path))
    path.write_text(text.replace(old,guarded))


def patch_ci_compatibility(root):
    """Keep upstream host tests valid on GitHub's virtual Apple Silicon Macs."""
    patch_dyld_tests(root/'dm/host/tests')
    path = root/'dm/host/tests/t_save_sync.c'
    if not path.exists(): return
    text = path.read_text()
    scenario = '"both changed: the report says conflict, with the cloud\'s device (%s)"'
    if scenario not in text: return
    old = 'strstr(line, "conflict=1") && strstr(line, "cfiles=1 ") && strstr(line, "cdevice=Mac")'
    fixed = 'strstr(line, "conflict=1") && strstr(line, "cfiles=1 ") && strstr(line, "cdevice=") && !strstr(line, "cdevice=- ")'
    upstream_model = 'snprintf(want, sizeof want, "cdevice=%s ", model);'
    upstream_fixed = 'strstr(line, "conflict=1") && strstr(line, "cfiles=1 ") && strstr(line, want)'
    if fixed in text or (upstream_model in text and upstream_fixed in text): return
    if text.count(old) != 1:
        raise RuntimeError('Upstream save-sync CI interface changed: '+str(path))
    path.write_text(text.replace(old, fixed))


def patch_dyld_tests(tests):
    # The shared-cache reservation differs across systems. Check that the
    # census counts system mappings and that the region report specifically
    # classifies the cache address the running process received from dyld.
    changes = {
        't_crash_diag.m': {
            'sgb < 10.0': 'sgb <= 0.0',
        },
        't_memstat.m': {
            'sys_mib >= 10240': 'saw_shared_cache',
            '#include <stdio.h>': '#include <stdio.h>\n#include <mach/mach.h>\n#include <mach-o/dyld_images.h>',
            'unsigned long long sys_mib = 0;': (
                'int saw_shared_cache = 0;\n'
                '        task_dyld_info_data_t dyld_info = {0};\n'
                '        mach_msg_type_number_t count = TASK_DYLD_INFO_COUNT;\n'
                '        uintptr_t cache = 0;\n'
                '        if (task_info(mach_task_self(), TASK_DYLD_INFO, (task_info_t)&dyld_info, &count) == KERN_SUCCESS\n'
                '                && dyld_info.all_image_info_addr) {\n'
                '            const struct dyld_all_image_infos *images = (const void *)(uintptr_t)dyld_info.all_image_info_addr;\n'
                '            cache = images->sharedCacheBaseAddress;\n'
                '        }'),
            'if (strcmp(cols[2], "system") == 0) sys_mib += strtoull(cols[1], NULL, 10);': (
                'if (cache && strcmp(cols[2], "system") == 0) {\n'
                '                        uint64_t start = strtoull(cols[0], NULL, 16);\n'
                '                        uint64_t length = strtoull(cols[1], NULL, 10) << 20;\n'
                '                        if (start <= cache && cache - start < length) saw_shared_cache = 1;\n'
                '                    }'),
        },
    }
    for name, replacements in changes.items():
        path = tests/name
        if not path.is_file(): continue
        text = path.read_text()
        threshold = next(iter(replacements))
        if threshold not in text: continue
        if any(text.count(old) != 1 for old in replacements):
            raise RuntimeError('Upstream shared-cache test interface changed: '+str(path))
        for old, new in replacements.items():
            text = text.replace(old, new)
        path.write_text(text)


def patch_metalfx_compatibility(root):
    path = root/'dm/gfx/nvn/nvn_mtl.m'
    if not path.exists(): return
    guard = '#if (defined(__MAC_OS_X_VERSION_MAX_ALLOWED) && __MAC_OS_X_VERSION_MAX_ALLOWED >= 270000) || (defined(__IPHONE_OS_VERSION_MAX_ALLOWED) && __IPHONE_OS_VERSION_MAX_ALLOWED >= 270000)'
    availability = 'if (@available(macOS 27.0, iOS 27.0, *))'
    original = path.read_text()
    text = guard_metalfx_output_motion(original, path, guard, availability)
    if 'colorContentOffsetX' not in text:
        if text != original: path.write_text(text)
        return
    available = availability+' {'
    warning = 'if (c->base[DLSS_COLOR][0]'
    # Keep the nonzero-origin warning on older SDKs as well as older systems.
    # Runtime availability alone cannot hide properties absent from SDK 26.
    properties = ('colorContentOffsetX', 'colorContentOffsetY', 'depthContentOffsetX', 'depthContentOffsetY',
                  'motionContentOffsetX', 'motionContentOffsetY', 'outputOffsetX', 'outputOffsetY')
    reactive = ('reactiveMaskContentOffsetX', 'reactiveMaskContentOffsetY')
    # The offsets may be assigned immediately or inside rec_cb_block from a
    # captured value. Match the complete assignment block, not its comment or
    # a closing brace elsewhere in the renderer.
    blocks = list(re.finditer(r'(?m)^(?P<indent> +)'+re.escape(available)+
                             r'[ \t]*(?://[^\n]*)?\n(?P<body>(?:[^\n]*\n)*?)(?P=indent)\}', text))
    blocks = [block for block in blocks if 'sc.colorContentOffsetX' in block['body']]
    reactive_counts = [text.count('sc.'+p) for p in reactive]
    if len(blocks) != 1 or any(text.count('sc.'+p) != 1 for p in properties) or reactive_counts not in ([0, 0], [1, 1]):
        raise RuntimeError('Upstream MetalFX offset interface changed: '+str(path))
    block = blocks[0]
    assignments = ''.join(block['body'].split())
    def expected_assignments(base, staged_output=False):
        result = ''.join(f'sc.{prop}=(NSUInteger){base}[{kind}][{axis}];'
                         for (kind, prefix) in (('DLSS_COLOR', 'colorContentOffset'), ('DLSS_DEPTH', 'depthContentOffset'),
                                                ('DLSS_MOTION', 'motionContentOffset'))
                         for axis, prop in enumerate((prefix+'X', prefix+'Y')))
        if reactive_counts == [1, 1]:
            result += ('if(bias){sc.reactiveMaskContentOffsetX=(NSUInteger)'+base+'[DLSS_BIAS][0];'
                       'sc.reactiveMaskContentOffsetY=(NSUInteger)'+base+'[DLSS_BIAS][1];}')
        output = 'stage_out?0:' if staged_output else ''
        return result + ''.join(f'sc.{prop}={output}(NSUInteger){base}[DLSS_OUTPUT][{axis}];'
                                for axis, prop in enumerate(('outputOffsetX', 'outputOffsetY')))
    expected = [expected_assignments(base) for base in ('c->base', 'a.base')]
    if 'stage_out' in assignments:
        expected = [expected_assignments('a.base', staged_output=True)]
        # A build without the offset properties must take the same staged
        # output path as an older OS, even when it runs on macOS/iOS 27.
        native_subout = ('    if (!g_dlss_no_native_subout) {\n'
                         f'        {availability} native_subout = 1;\n'
                         '    }')
        guarded_subout = f'{guard}\n{native_subout}\n#endif'
        if text.count(native_subout) != 2 or text.count(guarded_subout) not in (0, 2):
            raise RuntimeError('Upstream MetalFX staged output interface changed: '+str(path))
    tail = text[block.end():]
    legacy = tail.startswith(' else '+warning)
    deferred_warnings = [
        '    '+available+'} else if ('+base+'[DLSS_COLOR][0]'
        for base in ('c->base', 'a.base')
    ]
    guarded = assignments in expected and text[:block.start()].endswith(guard+'\n') and (
        tail.startswith(' else\n#endif\n'+block['indent']+warning) or tail.startswith('\n#endif\n'))
    if not guarded:
        deferred = [prefix for prefix in deferred_warnings if prefix in text]
        if assignments not in expected or (not legacy and
                (len(deferred) != 1 or text.count(deferred[0]) != 1)):
            raise RuntimeError('Upstream MetalFX offset interface changed: '+str(path))
        if legacy:
            tail = ' else\n#endif\n'+block['indent']+tail[len(' else '):]
        else:
            tail = '\n#endif'+tail
        text = text[:block.start()]+guard+'\n'+block[0]+tail
        if not legacy:
            # An SDK 26 build cannot set offsets even on OS 27, so keep warning there.
            text = text.replace(deferred[0], guard+'\n    '+available+'} else\n#endif\n    '+
                                deferred[0].split(' else ', 1)[1])
    if 'stage_out' in assignments and guarded_subout not in text:
        text = text.replace(native_subout, guarded_subout)

    # The reactive-mask usage spelling is also new in SDK 27. Preserve the
    # deprecated SDK 26 spelling as the compile-time fallback at each call site.
    # Match both branches and their diagnostic pragmas, including on reimport.
    usage = re.compile(
        r'(?m)^(?P<guard>'+re.escape(guard)+r'\n)?'
        r'(?P<new>(?P<indent> +)'+re.escape(availability)+r' (?P<name>\w+) = sc\.reactiveMaskTextureUsage;\n)'
        r'(?(guard)(?P=indent)else\n#endif\n)'
        r'(?P<pragmas>#pragma clang diagnostic push\n'
        r'#pragma clang diagnostic ignored "-Wdeprecated-declarations"[^\n]*\n)'
        r'(?P=indent)(?(guard)|else )(?P=name) = sc\.reactiveTextureUsage;\n'
        r'(?=#pragma clang diagnostic pop\b)')

    def guard_usage(match):
        if match['guard']: return match[0]
        indent = match['indent']
        return (f'{guard}\n{match["new"]}{indent}else\n#endif\n'
                f'{match["pragmas"]}{indent}{match["name"]} = sc.reactiveTextureUsage;\n')

    text, guarded_usages = usage.subn(guard_usage, text)
    if any(text.count('sc.'+prop) != guarded_usages for prop in ('reactiveMaskTextureUsage', 'reactiveTextureUsage')):
        raise RuntimeError('Upstream MetalFX reactive-mask interface changed: '+str(path))
    path.write_text(text)


def guard_metalfx_output_motion(text, path, guard, availability):
    if 'd.outputResolutionMotionVectorsEnabled' not in text:
        return text
    # SDK 26 builds must keep native_out_mv at zero even when run on OS 27,
    # so the scaler uses the existing downscale path and matching cache key.
    blocks = (
        ('    if (out_mv && !g_dlss_no_native_out_mv) {\n'
         f'        {availability} native_out_mv = 1;\n'
         '    }'),
        (f'    {availability} {{\n'
         '        if (native_out_mv) d.outputResolutionMotionVectorsEnabled = YES;\n'
         '    }'),
        f'        {availability} d.outputResolutionMotionVectorsEnabled = NO;',
    )
    if (text.count('d.outputResolutionMotionVectorsEnabled') != 2
            or any(text.count(block) != 1 for block in blocks)):
        raise RuntimeError('Upstream MetalFX output motion interface changed: '+str(path))
    for block in blocks:
        guarded = f'{guard}\n{block}\n#endif'
        if guarded not in text:
            text = text.replace(block, guarded)

    # The graphics test includes nvn_mtl.m and checks which path allocated a
    # downscale texture. Its expectation must agree with the build SDK too.
    test = path.parent.parent/'tests/t_dlss_mfx.m'
    if test.is_file():
        test_text = test.read_text()
        native_check = (
            f'    {availability} {{\n'
            '        CHECK(sc22 && sc22->out_mv && !sc22->mv_in, "macOS / iOS 27+ uses MetalFX outputResolutionMotionVectorsEnabled with no downscale texture");\n'
            '    }'
        )
        sdk_check = (
            f'{guard}\n{native_check} else\n#endif\n'
            '    {\n'
            '        CHECK(sc22 && !sc22->out_mv && sc22->mv_in, "without native output-size motion vectors, MetalFX uses the downscale texture");\n'
            '    }'
        )
        if sdk_check not in test_text:
            if test_text.count(native_check) != 1:
                raise RuntimeError('Upstream MetalFX output motion test changed: '+str(test))
            test.write_text(test_text.replace(native_check, sdk_check))
    return text


def asset_compression_patches(root):
    patches = ROOT/'scripts/patches'
    legacy = str(patches/'asset_compression.patch')
    fs = 'dm/host/hle_fs.c'
    if '\nstatic Result read_at(int fd, ' in (root/fs).read_text():
        return [
            [f'--exclude={fs}', legacy],
            [str(patches/'asset_compression_read_at.patch')],
        ]
    return [[legacy]]


def patch_asset_compression(root):
    # Apply against the staged tree, even when it is nested inside LumaNX.
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(root.parent))
    for args in asset_compression_patches(root):
        result = subprocess.run(['git', 'apply', *args], cwd=root, env=env,
                                capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError('Upstream asset compression interface changed: '+result.stderr.strip())


def sync(checkout, target):
    checkout, target = Path(checkout).resolve(), Path(target).resolve()
    sha = subprocess.check_output(['git', '-C', checkout, 'rev-parse', 'HEAD'], text=True).strip()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.nxnative-', dir=target.parent) as directory:
        stage = Path(directory)/'source'; stage.mkdir()
        paths = subprocess.check_output(['git', '-C', checkout, 'ls-files', '-z']).decode().split('\0')
        for name in filter(None, paths):
            rel = Path(name)
            if any(tree == rel or tree in rel.parents for tree in OMIT_TREES):
                continue
            if rel.parts[0] not in {'dm', 'scripts', 'docs', 'LICENSE', 'README.md'} or rel.name == 'AGENTS.md' or rel.suffix.lower() in OMIT_SUFFIXES:
                continue
            if (checkout/rel).is_symlink(): raise RuntimeError('Upstream symlink is not allowed: '+name)
            # Read committed bytes, never a builder's modified working copy.
            data = subprocess.check_output(['git', '-C', checkout, 'show', sha+':'+name])
            # Upstream's generated dav1d config has an extra blank EOF line.
            # Normalize only that file so the imported source passes diff checks.
            if name == 'dm/third_party/dav1d/config/config.h':
                data = data.rstrip(b'\n')+b'\n'
            dest = stage/rel; dest.parent.mkdir(parents=True, exist_ok=True); dest.write_bytes(data)
            if (checkout/rel).stat().st_mode & 0o111: dest.chmod(0o755)
        patch_controller(stage)
        patch_fullscreen_observer(stage/'dm/host/front_mac.m')
        patch_sdk_compatibility(stage)
        patch_ci_compatibility(stage)
        patch_asset_compression(stage)
        record = dict(schema=1, repository=UPSTREAM, revision=sha,
                      controllerPatch=hashlib.sha256((ROOT/'scripts/patches/controller_native.h').read_bytes()).hexdigest(), files=inventory(stage))
        (stage/'manifest.json').write_text(json.dumps(record, indent=2, sort_keys=True)+'\n')
        verify_bundle(stage)
        backup = Path(directory)/'previous'
        if target.exists(): target.rename(backup)
        try: stage.rename(target)
        except BaseException:
            if backup.exists(): backup.rename(target)
            raise
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', type=Path)
    parser.add_argument('--output', type=Path, default=ROOT/'Engine/nxnative')
    args = parser.parse_args()
    if args.checkout:
        record = sync(args.checkout, args.output)
    else:
        with tempfile.TemporaryDirectory(prefix='lumanx-upstream-') as directory:
            subprocess.run(['git', 'clone', '--depth', '1', UPSTREAM, directory], check=True)
            record = sync(directory, args.output)
    print('Imported nxnative '+record['revision']+' ('+str(len(record['files']))+' files)')


if __name__ == '__main__': main()
