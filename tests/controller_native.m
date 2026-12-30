// Exercise the actual nxnative Mac front end with Apple's writable snapshots.
#include "front_mac.m"
#include <assert.h>
#include <time.h>
#import <objc/runtime.h>

// Only replace device discovery, never the production input or slot logic.
static NSArray<GCController *> *testControllers;
@interface GCController (LayoutDiscovery)
+ (NSArray<GCController *> *)luma_testControllers;
@end
@implementation GCController (LayoutDiscovery)
+ (NSArray<GCController *> *)luma_testControllers { return testControllers ?: @[]; }
@end

int g_swkbd_min_chars;
static uint64_t received[DM_PLAYERS];
static int32_t axes[DM_PLAYERS][4];
void dm_input_set(uint64_t b, int32_t x, int32_t y, int32_t z, int32_t w) {(void)b;(void)x;(void)y;(void)z;(void)w;}
void dm_pad_set_player(int p,uint64_t b,int32_t x,int32_t y,int32_t z,int32_t w) {received[p]=b;axes[p][0]=x;axes[p][1]=y;axes[p][2]=z;axes[p][3]=w;}
void dm_pad_set(uint64_t b,int32_t x,int32_t y,int32_t z,int32_t w) {dm_pad_set_player(0,b,x,y,z,w);}
void dm_pad_players(uint32_t mask) {(void)mask;}
uint32_t dm_player_npad(int p) {return (uint32_t)p;}
// The controller applet queries HID service state. This input-only harness
// never opens that prompt; fail if it unexpectedly reaches the service.
int dm_players_reported(void) {abort();}
void dm_touch_set(const dm_touch *t,int n) {(void)t;(void)n;}
void dm_focus_set(int s) {(void)s;}
// No modal window should query the front end's focus state in these input tests.
int dm_focus_now(void) {abort();}
void dm_audio_suspend(int s) {(void)s;}
// Window focus pause belongs to the audio and clock services. The controller
// harness must not enter it. Older snapshots do not reference these stubs.
void dm_audio_pause(int on) {(void)on;abort();}
void dm_audio_mute_set(int on) {(void)on;abort();}
int dm_audio_muted(void) {abort();}
void dm_audren_pause(int on) {(void)on;abort();}
void guest_clock_freeze_for(int reason,int on) {(void)reason;(void)on;abort();}
void dm_gfx_suspend(int s) {(void)s;}
// The input tests never start a game window or drive its frame scheduler.
void dm_lan_apply_saved_peers(void) {abort();}
void dm_lan_discovery_start(void) {abort();}
int dm_oe_request_exit(void (*done)(void)) {(void)done;abort();}
uint64_t dm_gfx_capture_next(void (*cb)(void *, void *), void *ctx) {(void)cb;(void)ctx;abort();}
void dm_gfx_capture_cancel(uint64_t id) {(void)id;abort();}
void dm_fstep_settle(void) {abort();}
void mtl_present_edr(float potential, float live) {(void)potential;(void)live;abort();}
int mtl_link_vrr_120_hz(int hz) {(void)hz;abort();}
int mtl_hdr_requested(void) {abort();}
void mtl_hdr_set_requested(int mode) {(void)mode;abort();}
int mtl_hdr_game_native(void) {abort();}
int mtl_hdr_mode_shown(int requested, int native) {(void)requested;(void)native;abort();}
int mtl_hdr_mode_allowed(int mode, int native, int edr) {(void)mode;(void)native;(void)edr;abort();}
int mtl_hdr_mode_next(int shown, int native, int edr) {(void)shown;(void)native;(void)edr;abort();}
void dm_haptics_apple_init(void) {}
void dm_haptics_apple_controller(int p,GCController *c) {(void)p;(void)c;}
void dm_haptics_apple_shutdown(void) {}
#if __has_include("pad_switch2_apple.h")
// Replace the Bluetooth transport and service sinks, keeping the production
// Switch 2 front-end input, slot, rumble routing and cleanup paths under test.
static s2_pad *testSwitch2Pads;
static int switch2Active = -1;
static void (*rumbleSinks[DM_PLAYERS])(const dm_haptic_state *);
static unsigned joyClears[DM_PLAYERS][2];
int dm_switch2_start(const dm_switch2_front *front) {(void)front;abort();}
s2_pad *dm_switch2_pads(void) {return testSwitch2Pads;}
void dm_switch2_active(int on) {switch2Active=on;}
void dm_switch2_rumble(const dm_haptic_state *state) {(void)state;abort();}
void dm_haptics_apple_set_sink(int p,void (*sink)(const dm_haptic_state *)) {
    assert(p>=0&&p<DM_PLAYERS);rumbleSinks[p]=sink;
}
void dm_joy_set(int p,int side,uint64_t buttons,int32_t sx,int32_t sy) {
    assert(p>=0&&p<DM_PLAYERS&&side>=0&&side<2);
    // Only the front end's focus cleanup writes Joy-Con state here; report
    // decoding belongs to the transport and the engine's own protocol tests.
    assert(!buttons&&!sx&&!sy);joyClears[p][side]++;
}
#endif
// The front end now includes the cheats UI. This input-only harness never opens
// it; fail if it reaches those services instead of loading any player state.
// The engine's t_cheats suite exercises the real implementation separately.
int dm_cheats_found(void) {abort();}
int dm_cheats_ncheats(void) {abort();}
const char *dm_cheats_build(void) {abort();}
const char *dm_cheats_dir_path(void) {abort();}
int dm_cheats_nothers(void) {abort();}
const char *dm_cheats_other(int i) {(void)i;abort();}
const char *dm_cheat_name_at(int i) {(void)i;abort();}
const char *dm_cheat_why_at(int i) {(void)i;abort();}
int dm_cheat_kind_at(int i) {(void)i;abort();}
int dm_cheat_on_at(int i) {(void)i;abort();}
void dm_cheat_toggle(int i) {(void)i;abort();}
void dm_cheats_reload(void) {abort();}
int dm_cheat_flags_at(int i) {(void)i;abort();}
const char *dm_cheat_section_at(int i) {(void)i;abort();}
const char *dm_cheat_note_at(int i) {(void)i;abort();}
const char *dm_cheat_type_at(int i) {(void)i;abort();}
int dm_cheat_preview(int i,char *out,size_t cap) {(void)i;(void)out;(void)cap;abort();}
int dm_cheat_value_get(int i,char *out,size_t cap) {(void)i;(void)out;(void)cap;abort();}
int dm_cheat_value_set(int i,const char *text) {(void)i;(void)text;abort();}
const char *dm_cheat_value_bounds(int i) {(void)i;abort();}
int dm_cheats_master(void) {abort();}
void dm_cheats_master_set(int on) {(void)on;abort();}
int dm_cheats_safe(void) {abort();}
void dm_cheats_safe_restore(void) {abort();}
const char *dm_cheats_report(void) {abort();}
const char *dm_cheats_version(void) {abort();}
const char *dm_cheats_other_version(int i) {(void)i;abort();}
int dm_cheats_nskipped(void) {abort();}
const char *dm_cheats_skipped_name(int i) {(void)i;abort();}
const char *dm_cheats_skipped_why(int i) {(void)i;abort();}
int dm_cheats_nsources(void) {abort();}
const char *dm_cheats_source(int i) {(void)i;abort();}
// The input harness also never opens the NFC reader or loads game modules.
int dm_game_imports(const char *prefix) {(void)prefix;abort();}
int dm_amiibo_scan(const char *path) {(void)path;abort();}
void dm_amiibo_remove(void) {abort();}
int dm_amiibo_name(char *out, size_t cap) {(void)out;(void)cap;abort();}
// The front end now publishes GameController and passive HID motion to the
// service layer. Keep those sinks in the harness, like the pad/haptics sinks
// above; the host's own tests cover sensor fusion and HID packet decoding.
void dm_motion_set(int p,const float acc[3],const float rot[3]) {(void)p;(void)acc;(void)rot;}
void dm_motion_set_hid(int p,const float acc[3],const float rot[3],uint64_t ns) {(void)p;(void)acc;(void)rot;(void)ns;}
void dm_joy_attach(int p,uint32_t sides) {assert(p>=0&&p<DM_PLAYERS);(void)sides;}
void dm_motion_set_joy(int p,int side,const float acc[3],const float rot[3],uint64_t ns) {
    assert(p>=0&&p<DM_PLAYERS&&side>=0&&side<2);(void)acc;(void)rot;(void)ns;
}
static unsigned motion_clears[DM_PLAYERS], hid_motion_clears[DM_PLAYERS], joy_motion_clears[DM_PLAYERS][2];
void dm_motion_clear(int p) {assert(p>=0&&p<DM_PLAYERS);motion_clears[p]++;}
void dm_motion_clear_hid(int p) {assert(p>=0&&p<DM_PLAYERS);hid_motion_clears[p]++;}
void dm_motion_clear_joy(int p,int side) {assert(p>=0&&p<DM_PLAYERS&&side>=0&&side<2);joy_motion_clears[p][side]++;}
// Stick motion belongs to the HID service. The input harness never opens the
// game menu, and the engine's t_hid covers the real setting and sensor output.
int dm_stick_motion_enabled(void) {abort();}
void dm_stick_motion_set(int enabled) {(void)enabled;abort();}
uint64_t now_ns(void) {
    struct timespec t;assert(clock_gettime(CLOCK_MONOTONIC_RAW,&t)==0);
    return (uint64_t)t.tv_sec*1000000000ull+(uint64_t)t.tv_nsec;
}

// Snapshot controllers have no product identity. Override identity only; keep
// Apple's real GCExtendedGamepad elements and the production pad_read path.
@interface NamedController : GCController
@property NSString *testName;
@property NSString *testCategory;
@property GCExtendedGamepad *testPad;
@end
@implementation NamedController
- (NSString *)vendorName {return self.testName;}
- (NSString *)productCategory {return self.testCategory;}
- (GCExtendedGamepad *)extendedGamepad {return self.testPad;}
@end

@interface IdentityPad : GCExtendedGamepad
@property GCController *identity;
@property GCExtendedGamepad *backing;
@end
@implementation IdentityPad
- (GCController *)controller {return self.identity;}
- (GCControllerButtonInput *)buttonA {return self.backing.buttonA;}
- (GCControllerButtonInput *)buttonB {return self.backing.buttonB;}
- (GCControllerButtonInput *)buttonX {return self.backing.buttonX;}
- (GCControllerButtonInput *)buttonY {return self.backing.buttonY;}
- (GCControllerButtonInput *)buttonMenu {return self.backing.buttonMenu;}
- (GCControllerButtonInput *)buttonOptions {return self.backing.buttonOptions;}
- (GCControllerButtonInput *)leftShoulder {return self.backing.leftShoulder;}
- (GCControllerButtonInput *)rightShoulder {return self.backing.rightShoulder;}
- (GCControllerButtonInput *)leftTrigger {return self.backing.leftTrigger;}
- (GCControllerButtonInput *)rightTrigger {return self.backing.rightTrigger;}
- (GCControllerButtonInput *)leftThumbstickButton {return self.backing.leftThumbstickButton;}
- (GCControllerButtonInput *)rightThumbstickButton {return self.backing.rightThumbstickButton;}
- (GCControllerDirectionPad *)dpad {return self.backing.dpad;}
- (GCControllerDirectionPad *)leftThumbstick {return self.backing.leftThumbstick;}
- (GCControllerDirectionPad *)rightThumbstick {return self.backing.rightThumbstick;}
@end

static void set_window_focus(int focused) {
#if __has_include("front_mac_input.h")
    input_sync(focused, 0, 0);
#else
    if (focused) input_resume();
    else input_release();
#endif
}

int main(void) {
    @autoreleasepool {
#if __has_include("input_map.h")
        pad_map_default(&g_padmap);
#endif
        GCController *snapshot=[GCController controllerWithExtendedGamepad];
        NamedController *c=[NamedController new];
        IdentityPad *pad=[IdentityPad new];pad.identity=c;pad.backing=snapshot.extendedGamepad;c.testPad=pad;
        NSString *layoutPath=[NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
        c.testName=@"8BitDo 布局测试";c.testCategory=@"HID";
        NSString *physicalKey=luma_controller_key(c);
        assert([physicalKey isEqualToString:@"19:8BitDo 布局测试3:HID"]);
        NSDictionary *config=@{@"schema":@1,@"layouts":@{physicalKey:@"switchPosition",@"7:Unknown3:HID":@"future-mode"}};
        NSData *data=[NSJSONSerialization dataWithJSONObject:config options:0 error:NULL];
        assert([data writeToFile:layoutPath atomically:YES]);
        setenv("DM_CONTROLLER_LAYOUTS",layoutPath.UTF8String,1);
        for (NSString *bad in @[@"[]",@"null",@"{}",@"{\"schema\":2,\"layouts\":{}}",@"{\"schema\":1,\"layouts\":[]}",@"broken"]) {
            assert(luma_parse_controller_layouts([bad dataUsingEncoding:NSUTF8StringEncoding]).count==0);
        }
        // Use the production connection path. Focus resume only polls controllers
        // whose input handler is still installed, even if discovery lists them.
        Method discovery=class_getClassMethod(GCController.class,@selector(controllers));
        Method fixtureDiscovery=class_getClassMethod(GCController.class,@selector(luma_testControllers));
        method_exchangeImplementations(discovery,fixtureDiscovery);
        testControllers=@[c];
        pads_changed(nil);
        int p=pad_slot_of(&g_slots,(__bridge const void *)c);
        assert(p==0 && g_held[p]==c && pad.valueChangedHandler);
        GCControllerButtonInput *buttons[]={pad.buttonA,pad.buttonB,pad.buttonX,pad.buttonY};
        for (NSString *name in @[@"Nintendo Switch Pro Controller",@"Joy-Con (L/R)",@"Pro Controller",@"Xbox Wireless Controller",@"DualSense Wireless Controller",@"DualShock 4",@"Generic USB Controller"]) {
          for (NSString *category in @[@"HID",@"Switch Pro Controller",@"Nintendo Switch Joy-Con (L/R)"]) {
            c.testName=name;c.testCategory=category;
            // Nintendo's actual GameController ABI is label-based, as recorded
            // by upstream pad_apple.h (hardware-tested in nxnative PR #650).
            // The previous test incorrectly assumed buttonA meant physical B.
            uint64_t labels[]={DM_BTN_A,DM_BTN_B,DM_BTN_X,DM_BTN_Y};
            for(int i=0;i<4;i++) {
                [buttons[i] setValue:1];pad_read(pad);assert(received[p]==labels[i]);
                [buttons[i] setValue:0];pad_read(pad);assert(received[p]==0);
            }
          }
        }
        // Same model reconnects and different multiplayer slots use the same
        // exact-identity setting; another identity and a different mode do not.
        c.testName=@"8BitDo 布局测试";c.testCategory=@"HID";
        uint64_t physical[]={DM_BTN_B,DM_BTN_A,DM_BTN_Y,DM_BTN_X};
        for(int i=0;i<4;i++) {
            [buttons[i] setValue:1];pad_read(pad);assert(received[p]==physical[i]);
            [buttons[i] setValue:0];pad_read(pad);assert(received[p]==0);
        }
        NamedController *other=[NamedController new];other.testName=@"Other pad";other.testCategory=@"HID";
        IdentityPad *pad2=[IdentityPad new];pad2.identity=other;
        pad2.backing=[GCController controllerWithExtendedGamepad].extendedGamepad;other.testPad=pad2;
        testControllers=@[c,other];
        pads_changed(nil);
        int second=pad_slot_of(&g_slots,(__bridge const void *)other);
        assert(second==1 && g_held[second]==other && pad2.valueChangedHandler);
        [pad.buttonA setValue:1];[pad2.buttonA setValue:1];pad_read(pad);pad_read(pad2);
        assert(received[p]==DM_BTN_B && received[second]==DM_BTN_A);
        // A disconnect can arrive before the controller disappears from discovery.
        pads_changed(c);
        assert(!pad.valueChangedHandler && !g_held[p] && received[p]==0 && received[second]==DM_BTN_A);
        set_window_focus(0);assert(received[second]==0);
        set_window_focus(1);assert(received[p]==0 && received[second]==DM_BTN_A);
        pads_changed(nil);
        assert(pad_slot_of(&g_slots,(__bridge const void *)c)==p && g_held[p]==c);
        assert(pad.valueChangedHandler && received[p]==DM_BTN_B);
        c.testCategory=@"XInput";pad_read(pad);assert(received[p]==DM_BTN_A);
        c.testName=@"Unknown";c.testCategory=@"HID";pad_read(pad);assert(received[p]==DM_BTN_A);
        [pad.buttonA setValue:0];[pad2.buttonA setValue:0];pad_read(pad2);
        [[NSFileManager defaultManager] removeItemAtPath:layoutPath error:NULL];
        [pad.buttonA setValue:1];[pad.buttonB setValue:1];[pad.leftTrigger setValue:1];[pad.rightShoulder setValue:1];
        [pad.leftThumbstick setValueForXAxis:.75 yAxis:-.5];pad_read(pad);
        assert(received[p]==(DM_BTN_A|DM_BTN_B|DM_BTN_ZL|DM_BTN_R));assert(axes[p][0]>0&&axes[p][1]<0);
#if __has_include("motion_pro_mac.h")
        // A live synthetic Pro Controller (model zero in the per-model
        // transport) lets the front end pair it without opening a HID device.
        c.testCategory=@"Switch Pro Controller";
        testControllers=@[c,other];
        pro_device pro={.heard=now_ns()};
        g_pro_devices=&pro;
        pads_motion_changed(nil);
        unsigned clearsBeforeRelease=hid_motion_clears[p];
#endif
        set_window_focus(0);assert(received[p]==0&&axes[p][0]==0);pad_read(pad);assert(received[p]==0);
#if __has_include("motion_pro_mac.h")
        assert(hid_motion_clears[p]==clearsBeforeRelease+1);
#endif
        // A release while unfocused must be reflected by the resume poll.
        [pad.buttonB setValue:0];
        set_window_focus(1);
        assert(received[p]==(DM_BTN_A|DM_BTN_ZL|DM_BTN_R));
        assert(axes[p][0]>0 && axes[p][1]<0);
        testControllers=@[other];
        pads_changed(c);assert(received[p]==0&&axes[p][0]==0);assert(g_held[p]==nil);
#if __has_include("motion_pro_mac.h")
        assert(hid_motion_clears[p]==clearsBeforeRelease+2);
        g_pro_devices=NULL;
#endif
#if __has_include("motion_apple.h")
        assert(motion_clears[p]>0);
#endif
#if __has_include("pad_switch2_apple.h")
        // A synthetic Bluetooth pad exercises the new front-end paths without
        // scanning, pairing, sending rumble, or requiring a physical device.
        s2_pad bluetooth={0};snprintf(bluetooth.name,sizeof bluetooth.name,"Switch 2 fixture");
        bluetooth.st.pro.have=1;bluetooth.st.pro.pid=S2_PID_PRO;
        s2_cal_default(&bluetooth.st.pro.cal[0]);s2_cal_default(&bluetooth.st.pro.cal[1]);
        bluetooth.st.pro.r.buttons=S2_A|S2_R;
        bluetooth.st.pro.r.lx=3248;bluetooth.st.pro.r.ly=2048;
        bluetooth.st.pro.r.rx=2048;bluetooth.st.pro.r.ry=1448;
        testSwitch2Pads=&bluetooth;s2pad_attach(&bluetooth);
        int bp=s2pad_player(&bluetooth);assert(bp>=0&&bp<DM_PLAYERS);
        assert(rumbleSinks[bp]==dm_switch2_rumble);
        s2pad_read(&bluetooth);
        assert(received[bp]==(DM_BTN_A|DM_BTN_R)&&axes[bp][0]>0&&axes[bp][3]<0);
        set_window_focus(0);assert(switch2Active==0);
        assert(received[bp]==0&&axes[bp][0]==0&&axes[bp][3]==0);
        assert(joyClears[bp][0]==1&&joyClears[bp][1]==1);
        s2pad_read(&bluetooth);assert(received[bp]==0);
        set_window_focus(1);assert(switch2Active==1&&received[bp]==(DM_BTN_A|DM_BTN_R));
        testSwitch2Pads=NULL;s2pad_detach(&bluetooth);
        assert(s2pad_player(&bluetooth)==-1&&rumbleSinks[bp]==NULL);
        assert(received[bp]==0&&axes[bp][0]==0&&axes[bp][3]==0);
        puts("PASS: synthetic Switch 2 input, rumble routing, focus and disconnect cleanup");
#endif
        method_exchangeImplementations(discovery,fixtureDiscovery);
        puts("PASS: native GameController face buttons, combos, axes, focus and disconnect cleanup");
    }
    return 0;
}
