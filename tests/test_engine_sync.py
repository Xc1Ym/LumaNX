"""Daily engine synchronization uses committed sources and preserves good data on failure."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'Worker'),str(ROOT/'scripts')]
from bundled_engine import inventory, verify_bundle
from engine_fixture import make_engine
from sync_engine import asset_compression_patches, patch_ci_compatibility, patch_fullscreen_observer, patch_sdk_compatibility, sync


COMPRESSION_FILES = (
    'dm/host/compressed_asset_image.h',
    'dm/host/hle_fs.c',
    'dm/host/romfs_image.h',
    'dm/tools/romfs.py',
)


class EngineSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.source=make_engine(self.root/'upstream');self.target=self.root/'Engine/nxnative'
        (self.source/'LICENSE').write_text('Synthetic license fixture')
        self.front=self.source/'dm/host/front_mac.m'
        self.front.write_text('#include "haptics_apple.h"\nK(g.buttonB, DM_BTN_A); K(g.buttonA, DM_BTN_B); K(g.buttonY, DM_BTN_X); K(g.buttonX, DM_BTN_Y);   // by position: right A, bottom B, top X, left Y\n')
        ios=self.source/'dm/ios/Sources/DmGamepad.m';ios.parent.mkdir(parents=True)
        ios.write_text('#include "haptics_apple.h"\nK(g.buttonB, B_A); K(g.buttonA, B_B); K(g.buttonY, B_X); K(g.buttonX, B_Y);   // by position: right A, bottom B, top X, left Y\n')
        self.git('init','-q')
        # Recover the pre-patch files from the bundled snapshot for the upstream fixture.
        for name in COMPRESSION_FILES:
            dest = self.source/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT/'Engine/nxnative'/name, dest)
        for args in reversed(asset_compression_patches(self.source)):
            self.git('apply', '--reverse', *args)
        self.commit()

    def git(self,*args):
        return subprocess.check_output(['git','-C',str(self.source),*args],text=True,stderr=subprocess.STDOUT)

    def commit(self):
        self.git('add','.');self.git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','Synthetic upstream fixture')

    def tearDown(self):self.tmp.cleanup()

    def test_sync_uses_committed_bytes_and_reapplies_both_frontends(self):
        self.front.write_text('Uncommitted builder mutation must not be imported')
        (self.source/'untracked.keys').write_text('Synthetic private data')
        record=sync(self.source,self.target)
        self.assertEqual(record['revision'],self.git('rev-parse','HEAD').strip())
        self.assertEqual(record,verify_bundle(self.target))
        for name in ('dm/host/front_mac.m','dm/ios/Sources/DmGamepad.m'):
            self.assertIn('luma_face_buttons(g)',(self.target/name).read_text())
        self.assertFalse((self.target/'untracked.keys').exists())

    def test_asset_compression_is_reapplied_to_the_synchronized_tree(self):
        sync(self.source, self.target)
        for name in COMPRESSION_FILES:
            self.assertEqual((self.target/name).read_bytes(), (ROOT/'Engine/nxnative'/name).read_bytes())
        self.assertFalse((self.source/COMPRESSION_FILES[0]).exists())
        verify_bundle(self.target)

    def test_compression_is_independent_of_readfile_fd_initialization(self):
        # nxnative moved from raw descriptors to checked handles. The patch
        # must leave this adjacent line alone with either snapshot bundled.
        name = 'dm/host/hle_fs.c'
        fs = self.source/name
        original = fs.read_text()
        raw = 'int reprep = 0, fd = (int)h; int64_t base = 0;'
        checked = 'int reprep = 0, fd = -1; int64_t base = 0;'
        old, new = (raw, checked) if raw in original else (checked, raw)
        self.assertEqual(original.count(old), 1)
        fs.write_text(original.replace(old, new))
        self.commit()
        sync(self.source, self.target)
        bundled = (ROOT/'Engine/nxnative'/name).read_text()
        self.assertEqual((self.target/name).read_text(), bundled.replace(old, new))

    def test_asset_compression_drift_preserves_previous_snapshot(self):
        sync(self.source, self.target)
        before = inventory(self.target)
        romfs = self.source/'dm/tools/romfs.py'
        romfs.write_text(romfs.read_text().replace('def __init__(self, path):', 'def __init__(self, path, extra):'))
        self.commit()
        with self.assertRaisesRegex(RuntimeError, 'asset compression interface changed'):
            sync(self.source, self.target)
        self.assertEqual(inventory(self.target), before)
        verify_bundle(self.target)

    def test_interface_drift_preserves_previous_snapshot(self):
        sync(self.source,self.target);before=inventory(self.target)
        self.front.write_text('Upstream interface changed');self.commit()
        with self.assertRaisesRegex(RuntimeError,'interface changed'):sync(self.source,self.target)
        self.assertEqual(inventory(self.target),before)
        verify_bundle(self.target)

    def test_shared_face_helper_is_replaced_in_both_frontends(self):
        for name in ('dm/host/front_mac.m', 'dm/ios/Sources/DmGamepad.m'):
            path=self.source/name
            path.write_text('#include "haptics_apple.h"\nuint64_t m = dm_pad_face(g);   // by position, a Nintendo pad by its labels\n')
        self.commit()
        sync(self.source,self.target)
        for name in ('dm/host/front_mac.m', 'dm/ios/Sources/DmGamepad.m'):
            text=(self.target/name).read_text()
            self.assertIn('#include "controller_native.h"',text)
            self.assertIn('uint64_t m = luma_face_buttons(g);',text)
            self.assertNotIn('dm_pad_face(g)',text)
        verify_bundle(self.target)

    def test_ambiguous_or_missing_controller_anchors_preserve_snapshot(self):
        sync(self.source,self.target);before=inventory(self.target)
        original=self.front.read_text()
        for text in (original.replace('#include "haptics_apple.h"',''),
                     original+'uint64_t m = dm_pad_face(g);   // by position, a Nintendo pad by its labels\n',
                     original.replace('   // by position: right A, bottom B, top X, left Y','')):
            with self.subTest(text=text):
                self.front.write_text(text);self.commit()
                with self.assertRaisesRegex(RuntimeError,'controller interface changed'):
                    sync(self.source,self.target)
                self.assertEqual(inventory(self.target),before)
                verify_bundle(self.target)

    def test_binary_fuzz_corpus_is_omitted_but_harness_is_preserved(self):
        corpus=self.source/'dm/tools/fuzz/corpus/nso'
        corpus.mkdir(parents=True)
        (corpus/'huge-segment.nso').write_bytes(b'Synthetic parser input')
        (corpus/'other.bin').write_bytes(b'Synthetic parser input')
        harness=self.source/'dm/tools/fuzz/fuzz_nso.py'
        harness.write_text('# Synthetic harness source\n')
        self.commit()
        record=sync(self.source,self.target)
        self.assertFalse((self.target/'dm/tools/fuzz/corpus').exists())
        self.assertEqual((self.target/'dm/tools/fuzz/fuzz_nso.py').read_text(),harness.read_text())
        self.assertEqual(record,verify_bundle(self.target))

    def test_private_asset_outside_corpus_still_rejects_sync(self):
        sync(self.source,self.target);before=inventory(self.target)
        (self.source/'dm/unexpected.nso').write_bytes(b'Synthetic forbidden input')
        self.commit()
        with self.assertRaisesRegex(ValueError,'Private/generated engine asset'):
            sync(self.source,self.target)
        self.assertEqual(inventory(self.target),before)
        verify_bundle(self.target)

    def test_fullscreen_observer_only_weakens_the_callback_capture(self):
        cleanup = 'if (enter_obs) { [nc removeObserver:enter_obs]; enter_obs = nil; }'
        callback = (
            '            enter_obs = [nc addObserverForName:NSWindowDidEnterFullScreenNotification '
            'object:win queue:nil usingBlock:^(NSNotification *n) {\n'
            '                if (finished) return;\n'
            f'                {cleanup}\n'
            '                [win toggleFullScreen:nil];\n'
            '            }];\n'
        )
        # Both the finish block and timeout path also remove the same token.
        with self.front.open('a') as stream:
            stream.write(cleanup+'\n'+callback+cleanup+'\n')
        self.commit()
        sync(self.source, self.target)
        imported = self.target/'dm/host/front_mac.m'
        expected = ('            __weak NSNotificationCenter *weakCenter = nc;\n'
                    + callback.replace('[nc removeObserver:', '[weakCenter removeObserver:'))
        self.assertTrue(imported.read_text().endswith(cleanup+'\n'+expected+cleanup+'\n'))
        patch_fullscreen_observer(imported)
        verify_bundle(self.target)

    def test_ambiguous_fullscreen_callbacks_preserve_previous_snapshot(self):
        before = sync(self.source, self.target)
        with self.front.open('a') as stream:
            stream.write(('            enter_obs = [nc addObserverForName:NSWindowDidEnterFullScreenNotification '
                          'object:win queue:nil usingBlock:^(NSNotification *n) { [nc removeObserver:enter_obs]; }];\n') * 2)
        self.commit()
        with self.assertRaisesRegex(RuntimeError, 'fullscreen observer interface changed'):
            sync(self.source, self.target)
        self.assertEqual(verify_bundle(self.target), before)

    def test_save_sync_host_test_accepts_virtual_mac_device_name(self):
        path=self.source/'dm/host/tests/t_save_sync.c';path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text('CHECK(REPORT(R2, cloud4) && strstr(line, "conflict=1") && strstr(line, "cfiles=1 ") && strstr(line, "cdevice=Mac"),\n'
                        '      "both changed: the report says conflict, with the cloud\'s device (%s)", line);\n')
        self.commit();sync(self.source,self.target)
        imported=self.target/'dm/host/tests/t_save_sync.c';text=imported.read_text()
        self.assertIn('strstr(line, "cdevice=") && !strstr(line, "cdevice=- ")',text)
        self.assertNotIn('strstr(line, "cdevice=Mac")',text)
        patch_ci_compatibility(self.target);self.assertEqual(imported.read_text(),text)
        verify_bundle(self.target)

    def test_save_sync_host_test_accepts_upstream_dynamic_device_name(self):
        path=self.source/'dm/host/tests/t_save_sync.c';path.parent.mkdir(parents=True,exist_ok=True)
        text=('snprintf(want, sizeof want, "cdevice=%s ", model);\n'
              'CHECK(REPORT(R2, cloud4) && strstr(line, "conflict=1") && strstr(line, "cfiles=1 ") && strstr(line, want),\n'
              '      "both changed: the report says conflict, with the cloud\'s device (%s)", line);\n')
        path.write_text(text);self.commit();sync(self.source,self.target)
        imported=self.target/'dm/host/tests/t_save_sync.c'
        self.assertEqual(imported.read_text(),text)
        patch_ci_compatibility(self.target);self.assertEqual(imported.read_text(),text)
        verify_bundle(self.target)

    def test_save_sync_host_test_drift_preserves_previous_snapshot(self):
        sync(self.source,self.target);before=inventory(self.target)
        path=self.source/'dm/host/tests/t_save_sync.c';path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text('CHECK(changed_device_contract,\n'
                        '      "both changed: the report says conflict, with the cloud\'s device (%s)", line);\n')
        self.commit()
        with self.assertRaisesRegex(RuntimeError,'save-sync CI interface changed'):sync(self.source,self.target)
        self.assertEqual(inventory(self.target),before);verify_bundle(self.target)

    def test_phone_motion_sdk_guard_survives_sync_and_reapplication(self):
        ios=self.source/'dm/ios/Sources/DmGamepad.m'
        statement='    if (@available(iOS 27.0, *)) { g_motion.deviceMotionBody = body; g_motion_body = YES; LOG("front end: the phone\'s motion comes in the pad view\'s frame (deviceMotionBody)"); }'
        ios.write_text(ios.read_text()+statement+'\n');self.commit()
        sync(self.source,self.target)
        imported=self.target/'dm/ios/Sources/DmGamepad.m';before=imported.read_text()
        self.assertIn('#if defined(__IPHONE_OS_VERSION_MAX_ALLOWED) && __IPHONE_OS_VERSION_MAX_ALLOWED >= 270000\n'+statement,before)
        self.assertIn('#else\n    (void)body;',before)
        patch_sdk_compatibility(self.target);self.assertEqual(imported.read_text(),before)
        verify_bundle(self.target)

    def test_changed_phone_motion_interface_preserves_previous_snapshot(self):
        sync(self.source,self.target);before=inventory(self.target)
        ios=self.source/'dm/ios/Sources/DmGamepad.m'
        ios.write_text(ios.read_text()+'g_motion.deviceMotionBody = body; // changed upstream interface\n');self.commit()
        with self.assertRaisesRegex(RuntimeError,'phone motion interface changed'):sync(self.source,self.target)
        self.assertEqual(inventory(self.target),before);verify_bundle(self.target)

    def test_reformatted_phone_motion_interface_preserves_previous_snapshot(self):
        sync(self.source,self.target);before=inventory(self.target)
        ios=self.source/'dm/ios/Sources/DmGamepad.m';original=ios.read_text()
        for statement in ('g_motion.deviceMotionBody=body;',
                          'g_motion.deviceMotionBody =\n    body;',
                          'g_motion . deviceMotionBody = body;'):
            with self.subTest(statement=statement):
                ios.write_text(original+statement+'\n');self.commit()
                with self.assertRaisesRegex(RuntimeError,'phone motion interface changed'):
                    sync(self.source,self.target)
                self.assertEqual(inventory(self.target),before);verify_bundle(self.target)

    @unittest.skipUnless(sys.platform=='darwin','Objective-C SDK compatibility check needs Apple clang')
    def test_phone_motion_compiles_with_and_without_sdk27_declaration(self):
        ios=self.source/'dm/ios/Sources/DmGamepad.m'
        ios.write_text('    if (@available(iOS 27.0, *)) { g_motion.deviceMotionBody = body; g_motion_body = YES; LOG("front end: the phone\'s motion comes in the pad view\'s frame (deviceMotionBody)"); }\n')
        patch_sdk_compatibility(self.source);guarded=ios.read_text()
        for sdk in (260500,270000):
            with self.subTest(sdk=sdk):
                declaration='@property void *deviceMotionBody;' if sdk>=270000 else ''
                source=(f'#define __IPHONE_OS_VERSION_MAX_ALLOWED {sdk}\n#define YES 1\n#define LOG(...) ((void)0)\n'
                    '@interface CMMotionManager\n'+declaration+'\n@end\n'
                    'static CMMotionManager *g_motion; static int g_motion_body;\n'
                    'void phone_motion_start(void *body) {\n'+guarded+'}\n')
                result=subprocess.run(['xcrun','clang','-target','arm64-apple-ios26.0','-x','objective-c','-fsyntax-only','-'],
                    input=source,text=True,capture_output=True)
                self.assertEqual(result.returncode,0,result.stderr)

    def metalfx_source(self, deferred=False, reactive=False, staged=False, suboutput=False):
        base='a.base' if deferred else 'c->base'
        indent='        ' if deferred else '    '
        assignments='\n'.join(f'{indent}    sc.{name} = (NSUInteger){base}[{kind}][{axis}];'
            for kind,prefix in [('DLSS_COLOR','colorContentOffset'),('DLSS_DEPTH','depthContentOffset'),('DLSS_MOTION','motionContentOffset')]
            for axis,name in enumerate([prefix+'X',prefix+'Y']))
        if reactive:
            assignments+=f'\n{indent}    if (bias) {{ sc.reactiveMaskContentOffsetX = (NSUInteger){base}[DLSS_BIAS][0]; sc.reactiveMaskContentOffsetY = (NSUInteger){base}[DLSS_BIAS][1]; }}'
        output='stage_out ? 0 : ' if suboutput else ''
        assignments+='\n'+'\n'.join(f'{indent}    sc.{name} = {output}(NSUInteger){base}[DLSS_OUTPUT][{axis}];'
            for axis,name in enumerate(['outputOffsetX','outputOffsetY']))
        path=self.source/'dm/gfx/nvn/nvn_mtl.m';path.parent.mkdir(parents=True,exist_ok=True)
        available='if (@available(macOS 27.0, iOS 27.0, *)) {'
        warning_base='a.base' if staged else 'c->base'
        warning=f'if ({warning_base}[DLSS_COLOR][0] || {warning_base}[DLSS_OUTPUT][1]) {{\n        MLOG("nonzero origin");\n    }}\n'
        block=indent+available+'   // SDK 27 offsets\n'+assignments+'\n'+indent+'}'
        availability='if (@available(macOS 27.0, iOS 27.0, *))'
        usage=('    if (bias) {\n        MTLTextureUsage u;\n        '+availability+' u = sc.reactiveMaskTextureUsage;\n'
               '#pragma clang diagnostic push\n#pragma clang diagnostic ignored "-Wdeprecated-declarations"\n'
               '        else u = sc.reactiveTextureUsage;\n#pragma clang diagnostic pop\n    }\n') if reactive else ''
        if staged:
            usage += usage.replace('MTLTextureUsage u;', 'MTLTextureUsage mask_usage = 0;').replace(' u =', ' mask_usage =')
        if suboutput:
            native = ('{\n    int native_subout = 0;\n    if (!g_dlss_no_native_subout) {\n'
                      f'        {availability} native_subout = 1;\n    }}\n}}\n')
            usage += '    int g_dlss_no_native_subout = 0, stage_out = 0;\n'+native*2
        if deferred:
            capture='    const struct C a = *c;\n'
            probe='    '+available+'} else '+warning
            path.write_text(usage+(capture+probe if staged else probe+capture)+
                            '    void (^encode)(void) = ^{\n'+block+'\n    };\n    encode();\n')
        else:
            path.write_text(usage+block+' else '+warning)
        return path

    @unittest.skipUnless(sys.platform=='darwin','SDK compilation needs Apple clang')
    def test_metalfx_offsets_compile_on_old_and_new_mac_and_ios_sdks(self):
        self.check_metalfx_compilation(deferred=False,reactive=False)
        self.check_metalfx_compilation(deferred=True,reactive=False)
        self.check_metalfx_compilation(deferred=True,reactive=True)
        self.check_metalfx_compilation(deferred=True,reactive=True,staged=True)
        self.check_metalfx_compilation(deferred=True,reactive=True,staged=True,suboutput=True)

    def check_metalfx_compilation(self, deferred, reactive, staged=False, suboutput=False):
        path=self.metalfx_source(deferred,reactive,staged,suboutput);original=path.read_text();patch_sdk_compatibility(self.source)
        guarded=path.read_text();patch_sdk_compatibility(self.source)
        self.assertEqual(path.read_text(),guarded)
        warning_base='a.base' if staged else 'c->base'
        self.assertIn(f'#endif\n    if ({warning_base}[DLSS_COLOR][0]',guarded)
        if staged: self.assertEqual(guarded.count('else\n#endif\n#pragma clang diagnostic push'),2)
        self.assertEqual(guarded.count('MLOG("nonzero origin")'),1)
        for target,macro in [('arm64-apple-macos26.0','__MAC_OS_X_VERSION_MAX_ALLOWED'),('arm64-apple-ios26.0','__IPHONE_OS_VERSION_MAX_ALLOWED')]:
            for sdk in (260600,270000):
                with self.subTest(target=target,sdk=sdk,deferred=deferred):
                    names=['colorContentOffsetX','colorContentOffsetY','depthContentOffsetX','depthContentOffsetY','motionContentOffsetX','motionContentOffsetY','outputOffsetX','outputOffsetY']
                    if reactive:names+=['reactiveMaskContentOffsetX','reactiveMaskContentOffsetY','reactiveMaskTextureUsage']
                    declarations=''.join('@property unsigned long '+name+';\n' for name in names) if sdk>=270000 else ''
                    declarations+=('@property unsigned long reactiveTextureUsage;\n' if reactive else '')
                    prefix=(f'#define {macro} {sdk}\n#define MLOG(...) ((void)0)\n'
                        'typedef unsigned long NSUInteger, MTLTextureUsage; enum {DLSS_COLOR,DLSS_DEPTH,DLSS_MOTION,DLSS_BIAS,DLSS_OUTPUT};\n'
                        'struct C {int base[5][2];};\n@protocol Scaler\n'+declarations+'@end\nvoid run(id<Scaler> sc,struct C *c) { int bias=1;\n')
                    command=['xcrun','clang','-target',target,'-x','objective-c','-fblocks','-fsyntax-only','-']
                    result=subprocess.run(command,input=prefix+guarded+'}\n',text=True,capture_output=True)
                    self.assertEqual(result.returncode,0,result.stderr)
                    if suboutput:
                        preprocessed = subprocess.run(command[:-2]+['-E', '-P', '-'],
                                                      input=prefix+guarded+'}\n', text=True, capture_output=True, check=True)
                        self.assertEqual(preprocessed.stdout.count('native_subout = 1;'), 2 if sdk >= 270000 else 0)
                    if sdk<270000:
                        broken=subprocess.run(command,input=prefix+original+'}\n',text=True,capture_output=True)
                        self.assertNotEqual(broken.returncode,0)

    def test_deferred_metalfx_offsets_survive_sync_and_reapplication(self):
        self.metalfx_source(deferred=True);self.commit()
        sync(self.source,self.target)
        imported=self.target/'dm/gfx/nvn/nvn_mtl.m';before=imported.read_text()
        self.assertIn('#endif\n    if (c->base[DLSS_COLOR][0]',before)
        self.assertIn('sc.colorContentOffsetX = (NSUInteger)a.base[DLSS_COLOR][0]',before)
        patch_sdk_compatibility(self.target)
        self.assertEqual(imported.read_text(),before)
        verify_bundle(self.target)

    @unittest.skipUnless(sys.platform == 'darwin', 'SDK compilation needs Apple clang')
    def test_metalfx_output_motion_compiles_on_old_and_new_mac_and_ios_sdks(self):
        path = self.source/'dm/gfx/nvn/nvn_mtl.m'
        path.parent.mkdir(parents=True, exist_ok=True)
        original = '''int motion(id<Descriptor> d, int out_mv, int g_dlss_no_native_out_mv) {
    int native_out_mv = 0;
    if (out_mv && !g_dlss_no_native_out_mv) {
        if (@available(macOS 27.0, iOS 27.0, *)) native_out_mv = 1;
    }
    if (@available(macOS 27.0, iOS 27.0, *)) {
        if (native_out_mv) d.outputResolutionMotionVectorsEnabled = YES;
    }
    if (native_out_mv && !make_scaler()) {
        if (@available(macOS 27.0, iOS 27.0, *)) d.outputResolutionMotionVectorsEnabled = NO;
        native_out_mv = 0;
    }
    return native_out_mv;
}
'''
        path.write_text(original)
        patch_sdk_compatibility(self.source)
        patched = path.read_text()
        patch_sdk_compatibility(self.source)
        self.assertEqual(path.read_text(), patched)

        for platform, macro in [('macos', '__MAC_OS_X_VERSION_MAX_ALLOWED'), ('ios', '__IPHONE_OS_VERSION_MAX_ALLOWED')]:
            command = ['xcrun', 'clang', '-target', f'arm64-apple-{platform}26.0',
                       '-x', 'objective-c', '-Werror=unguarded-availability', '-fsyntax-only', '-']
            for sdk in (260600, 270000):
                with self.subTest(platform=platform, sdk=sdk):
                    property_decl = '@property int outputResolutionMotionVectorsEnabled;\n' if sdk >= 270000 else ''
                    preamble = (f'#define {macro} {sdk}\n#define YES 1\n#define NO 0\n'
                                f'int make_scaler(void);\n@protocol Descriptor\n{property_decl}@end\n')
                    result = subprocess.run(command, input=preamble+patched, text=True, capture_output=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    preprocessed = subprocess.run(command[:-2]+['-E', '-P', '-'],
                                                  input=preamble+patched, text=True, capture_output=True)
                    self.assertEqual(preprocessed.returncode, 0, preprocessed.stderr)
                    self.assertEqual('native_out_mv = 1;' in preprocessed.stdout, sdk >= 270000)
                    if sdk < 270000:
                        broken = subprocess.run(command, input=preamble+original, text=True, capture_output=True)
                        self.assertNotEqual(broken.returncode, 0)
                        self.assertIn('outputResolutionMotionVectorsEnabled', broken.stderr)

    def test_metalfx_interface_drift_preserves_previous_snapshot(self):
        for deferred in (False,True):
            with self.subTest(deferred=deferred):
                path=self.metalfx_source(deferred);self.commit();sync(self.source,self.target)
                before=inventory(self.target);original=path.read_text()
                for changed in (original.replace('sc.outputOffsetY','sc.newOutputOffsetY'),
                                original.replace('[DLSS_OUTPUT][1]','[DLSS_OUTPUT][0]'),
                                original+original):
                    path.write_text(changed);self.commit()
                    with self.assertRaisesRegex(RuntimeError,'MetalFX offset interface changed'):sync(self.source,self.target)
                    self.assertEqual(inventory(self.target),before);verify_bundle(self.target)


if __name__=='__main__':unittest.main()
