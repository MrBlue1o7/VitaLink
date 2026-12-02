"""v0.5: stick conversion (LBP 'down' report), mapping model, visual mapper logic, rear-touch mode,
keyboard/mouse translation. Runs headless: python3 tests/test_mapping_v05.py (from deck/)."""
import argparse, json, os, sys, tempfile
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
sys.path.insert(0, os.getcwd()); sys.path.insert(0, os.path.join(os.getcwd(), "vendor"))
import warnings; warnings.filterwarnings("ignore")
import sdl2
import vitalink_app as app
import vitalink_mapping as vm
import vitalink_usbinput as usbin

ok = []
def check(name, cond, info=""):
    assert cond, "%s FAILED %s" % (name, info)
    ok.append(name)

# ------------------------------------------------------------ 1. stick conversion
def stick_v044(x, y, deadzone):   # verbatim copy of 0.4.4 (vitalink_app.py lines 655-663 at 9ea262c)
    fx, fy = x / 32767.0, y / 32767.0
    mag = (fx * fx + fy * fy) ** 0.5
    if mag < deadzone:
        return None
    k = min(1.0, (mag - deadzone) / (1 - deadzone)) / mag
    to = lambda v: max(0, min(255, int(round(128 + v * k * 127.5))))
    return (to(fx), to(fy))

sv = app.stick_value
check("full down -> Vita Y 255", sv(0, 32767, 0.15) == (128, 255), sv(0, 32767, 0.15))
check("full up -> Vita Y 0", sv(0, -32768, 0.15) == (128, 0), sv(0, -32768, 0.15))
check("full right -> X 255", sv(32767, 0, 0.15) == (255, 128))
check("full left -> X 0", sv(-32768, 0, 0.15) == (0, 128))
check("0.4.4 also sends 255 for full down", stick_v044(0, 32767, 0.15) == (128, 255))
same = all(sv(x, y, dz) == stick_v044(x, y, dz)
           for dz in (0.0, 0.1, 0.15, 0.2, 0.3)
           for x in range(-32768, 32768, 2731) for y in range(-32768, 32768, 2731) if (x, y) != (0, 0) or dz > 0)
check("defaults give exactly the 0.4.4 values (grid of 625 points x 5 deadzones)", same)
# up/down symmetry: the same push up or down moves the same distance from centre (+-1 for 255 vs 0 ends)
for frac in (0.2, 0.3, 0.5, 0.7, 0.9, 1.0):
    d = sv(0, int(32767 * frac), 0.15); u = sv(0, -int(32767 * frac), 0.15)
    check("symmetric %.1f" % frac, abs((d[1] - 128) - (128 - u[1])) <= 1, (d, u))
check("inside deadzone -> released", sv(0, int(32767 * 0.14), 0.15) is None)
check("just past deadzone -> barely moved", sv(0, int(32767 * 0.2), 0.15)[1] < 140)
# anti-deadzone: output starts at the given fraction (for games with their own inner deadzone)
v = sv(0, int(32767 * 0.16), 0.15, anti_deadzone=0.3)
check("anti-deadzone 0.3 starts near 128+38", 165 <= v[1] <= 168, v)
check("anti-deadzone keeps full = 255", sv(0, 32767, 0.15, anti_deadzone=0.3) == (128, 255))
# outer: a Deck stick that only reaches 90% still gives a full Vita push
check("outer 0.9 -> 90% push is full down", sv(0, int(32767 * 0.9), 0.15, outer=0.9) == (128, 255))
check("default outer -> 90% push is not full", sv(0, int(32767 * 0.9), 0.15)[1] < 255)
check("wire value of full down", usbin.build_packet(usbin.state_from_desired({"stick:left-stick": (128, 255)}), 0)[13] == 255)

# ------------------------------------------------------------ 2. mapping model == old settings
def norm(m): return {k: sorted(map(repr, v)) for k, v in m.items() if v}
for conf in ({}, {"PROFILE": "shooter"}, {"PROFILE": "classic"},
             {"MAP_RT": "r1", "MAP_LT": "l1", "MAP_R3": "front:1700,900", "MAP_RB": "r1+rear-ur"},
             {"MAP_A": "cross+front:960,544", "MAP_PADDLE2": "l2", "MAP_Y": "none"}):
    _, old, _ = app.build_mapping(conf)
    prof = app.profile_for_editing(conf)
    _, new, probs = app.build_mapping(conf, spec=prof.to_spec())
    check("visual profile == PROFILE/MAP_* %r" % conf, norm(old) == norm(new) and not probs, (norm(old), norm(new)))
    rt = vm.Profile.from_json(json.loads(json.dumps(prof.to_json())))
    check("json round trip %r" % conf, rt.to_json() == prof.to_json())
p = app.profile_for_editing({"MAP_R3": "front:1700,900"})
check("custom screen tap kept", p.bindings.get("front@1700,900") == ["R3"], p.bindings)
check("grid tap recognised", app.profile_for_editing({"MAP_A": "front:960,544"}).bindings.get("front_mc") == ["A"])
for bad, msg in (({"schema": "x"}, "not a Vita Link"), ({"schema": vm.SCHEMA, "version": 99}, "newer"),
                 ({"schema": vm.SCHEMA, "version": 0}, "bad mapping version")):
    try: vm.Profile.from_json(bad); check("reject " + msg, False)
    except vm.MappingError as e: check("reject " + msg, msg in str(e), str(e))
p = vm.Profile.from_json({"schema": vm.SCHEMA, "version": 1, "bindings": {"cross": ["A", "NOPE"], "select": ["B"],
                          "left_stick": ["A"], "warp": ["B"]}, "options": {"touchscreen": "sideways"}})
check("bad entries dropped with reasons", p.bindings == {"cross": ["A"]} and len(p.load_problems) == 5, (p.bindings, p.load_problems))

# ------------------------------------------------------------ 3. editor (press-to-bind, undo)
ed = vm.Editor(app.profile_for_editing({}))
r = ed.bind("triangle", "RB")
check("bind moves the Deck control off its old Vita input", r["moved_from"] == ["r1"] and "r1" not in ed.profile.bindings, r)
check("bind replaces", ed.profile.bindings["triangle"] == ["RB"] and r["replaced"] == ["Y"])
check("unmapped shows the casualties", set(ed.profile.unmapped()) == {"r1"}, ed.profile.unmapped())
check("dirty", ed.dirty)
ed.undo(); check("undo", ed.profile.bindings["triangle"] == ["Y"] and ed.profile.bindings["r1"] == ["RB"] and not ed.dirty)
ed.redo(); check("redo", ed.profile.bindings["triangle"] == ["RB"])
for tid, src in (("select", "A"), ("motion", "A"), ("left_stick", "A"), ("cross", "LEFT_STICK")):
    try: ed.bind(tid, src); check("refuse %s<-%s" % (tid, src), False)
    except vm.MappingError: check("refuse %s<-%s" % (tid, src), True)
ed.swap("left_stick", "right_stick")
check("swap sticks", ed.profile.stick_sources() == {"left-stick": "RIGHT_STICK", "right-stick": "LEFT_STICK"})
ed.bind("circle", "KEY:Space"); check("keyboard source", ed.profile.key_bindings() == {"Space": ["circle"]})
ed.set_option("touchscreen", "rear"); check("option", ed.profile.options == {"touchscreen": "rear"})
tmp = tempfile.mkdtemp()
ed.profile.name = "my controls!"
path = vm.save_profile(tmp, ed.profile)
check("save path sanitised", path.endswith("mappings/my-controls.json"), path)
vm.save_profile(tmp, ed.profile); check("backup kept", os.path.exists(path + ".bak"))
loaded, probs = app.load_visual_mapping({}, base_dir=tmp)
check("active mapping loads", loaded is not None and loaded.to_json() == ed.profile.to_json() and not probs, probs)
check("MAPPING=off ignores it", app.load_visual_mapping({"MAPPING": "off"}, base_dir=tmp)[0] is None)
open(path, "w").write("{broken")
l2, probs = app.load_visual_mapping({}, base_dir=tmp)
check("broken file falls back to PROFILE/MAP_* with a message", l2 is None and probs and "not used" in probs[0], probs)

# ------------------------------------------------------------ 4. rear slots (L3+R3 together)
_, m, _ = app.build_mapping({})
slots = {m["L3"][0][1], m["R3"][0][1], m["LT"][0][1], m["RT"][0][1]}
check("four rear zones use four slots", len(slots) == 4, slots)
st = usbin.state_from_desired({m["L3"][0][1]: m["L3"][0][2], m["R3"][0][1]: m["R3"][0][2]})
check("L3+R3 -> two rear touches", sum(1 for q in st.rear if q) == 2, st.rear)

# ------------------------------------------------------------ 5. the app's real input path with a fake pad
BTN, AX = {}, {}
sdl2.SDL_GameControllerGetButton = lambda pad, b: 1 if BTN.get(b) else 0
sdl2.SDL_GameControllerGetAxis = lambda pad, a: AX.get(a, 0)
def make_app(**kw):
    a = argparse.Namespace(conf={"MAPPING": "off"}, profile=None, mapping=None, log=False, log_file="/dev/null", host="127.0.0.1",
                           port=1, dry_run=True, stick_hz=30, stick_step=2, controls="wifi", vita_screen="on", smooth=False,
                           fullscreen=False, deadzone=0.15, anti_deadzone=0.0, stick_outer=1.0, mouse_gain=0.08,
                           touchscreen="front", mouse="touch", wifi_saver=False, capture=(960, 544), fps=60, audio=False)
    for k, v in kw.items(): setattr(a, k, v)
    x = app.App(a); x.pad = object(); return x
A = make_app()
def desired(now=10.0):
    return A.build_desired(now)
BTN.clear(); AX.clear(); AX[sdl2.SDL_CONTROLLER_AXIS_LEFTY] = 32767
check("app: Deck stick full down -> Vita left stick (128,255)", desired().get("stick:left-stick") == (128, 255), desired())
AX.clear(); BTN[sdl2.SDL_CONTROLLER_BUTTON_DPAD_DOWN] = 1
check("app: D-pad down -> Vita down", desired().get("btn:down") is True)
BTN[sdl2.SDL_CONTROLLER_BUTTON_BACK] = 1
d = desired(); check("app: View + D-pad down is the screen hotkey, not Vita down (unchanged)", "btn:down" not in d)
BTN.clear(); A.prev_pad = {}; A.sel_down_t = None; desired(11.0)
A.fingers = {1: (100, 200)}
check("app: touchscreen front by default", desired(12.0).get("touch:front-touch 0") == (100, 200))
A.toggle_touchscreen(12.0)
check("app: switching lifts fingers (no stuck touch)", not A.fingers)
A.fingers = {1: (100, 200)}
d = desired(12.1); check("app: rear mode -> finger on the Vita rear", d.get("touch:rear-touch 0") == (100, 200) and "touch:front-touch 0" not in d, d)
check("app: rear-mode packet", usbin.state_from_desired(d).rear[0] == (100, 200))
A.toggle_touchscreen(12.2); A.fingers = {}
# visual profile: swapped sticks + keyboard key, applied live
prof = app.profile_for_editing({}); e2 = vm.Editor(prof); e2.swap("left_stick", "right_stick"); e2.bind("circle", "KEY:Space")
A.apply_profile(e2.profile)
AX[sdl2.SDL_CONTROLLER_AXIS_LEFTY] = 32767
d = desired(13.0); check("app: swapped sticks", d.get("stick:right-stick") == (128, 255) and "stick:left-stick" not in d, d)
AX.clear(); A.keys = {sdl2.SDLK_SPACE}
check("app: keyboard Space -> circle", desired(13.1).get("btn:circle") is True)
A.keys = set()
# mouse -> right stick
A.options["mouse"] = "right-stick"
A.mouse_stick, A.mouse_stick_t = app.mouse_to_stick(20, 0, 0.08), 14.0
check("app: mouse right-stick", desired(14.01).get("stick:right-stick") == (255, 128), desired(14.01))
check("app: mouse stick recentres", "stick:right-stick" not in desired(14.2))
A.options["mouse"] = "touch"

# ------------------------------------------------------------ 6. visual mapper logic (headless, fake pad)
import vitalink_mapper as mp
sdl2.SDL_Init(sdl2.SDL_INIT_VIDEO)
win = sdl2.SDL_CreateWindow(b"t", 0, 0, mp.W, mp.H, sdl2.SDL_WINDOW_HIDDEN)
ren = sdl2.SDL_CreateRenderer(win, -1, sdl2.SDL_RENDERER_SOFTWARE)
saved, closed, quit_ = [], [], []
ed = vm.Editor(app.profile_for_editing({}))
ctx = {"get_pad": lambda: None, "stick_value": lambda x, y: sv(x, y, 0.15), "save": lambda p: saved.append(p) or "/tmp/t.json",
       "close": lambda: closed.append(1), "video_tex": lambda: None, "fallback_draw": app.draw_text, "quit": lambda: quit_.append(1)}
M = mp.Mapper(ren, ed, ctx)
def frame(t, on=(), sticks=None, back=False):
    M.fake_pad = {"on": list(on), "sticks": sticks or {}, "back": back}; M.tick(t); M.render(t)
frame(0.0)
M.focus = "triangle"
frame(0.1, ["A"]); check("mapper: A opens capture", M.capture and M.capture["target"] == "triangle")
frame(0.2, ["A"]); check("mapper: not armed while A still held", not M.capture["armed"])
frame(0.3); frame(0.4, ["RT"])
check("mapper: press-to-bind R2 -> Triangle", ed.profile.bindings["triangle"] == ["RT"] and M.capture is None)
check("mapper: R2 moved off rear upper right, now unmapped", "rear_ur" in ed.profile.unmapped())
frame(0.5); frame(0.6, ["LB"]); check("mapper: L1 = undo", ed.profile.bindings["triangle"] == ["Y"])
frame(0.7); frame(0.8, ["RB"]); check("mapper: R1 = redo", ed.profile.bindings["triangle"] == ["RT"])
frame(0.9); M.focus = "left_stick"; frame(1.0, ["A"]); frame(1.1); frame(1.2, sticks={"RIGHT_STICK": (0.0, 0.9)})
check("mapper: stick capture", ed.profile.bindings["left_stick"] == ["RIGHT_STICK"], ed.profile.bindings)
frame(1.3); M.focus = "cross"; frame(1.4, ["A"]); frame(1.5); frame(7.0)
check("mapper: capture times out", M.capture is None)
frame(7.1); M.focus = "cross"; frame(7.2, ["A"]); frame(7.3); frame(7.4, back=True)
check("mapper: View cancels capture", M.capture is None and ed.profile.bindings["cross"] == ["A"])
frame(7.5); M.focus = "select"; frame(7.6, ["A"]); check("mapper: Select is fixed", M.capture is None and "View" in M.toast)
frame(7.7); frame(7.8, ["Y"]); check("mapper: Y flips to rear", M.view == "rear")
M.focus = "opt_touch"; frame(7.9); frame(8.0, ["A"]); check("mapper: touchscreen option", ed.profile.options.get("touchscreen") == "rear")
frame(8.1); frame(8.2, ["B"]); check("mapper: B with unsaved changes asks first", not closed)
frame(8.3); frame(8.4, ["START"]); check("mapper: Menu saves", saved and not ed.dirty)
frame(8.5); frame(8.6, ["B"]); check("mapper: B closes when saved", closed)
for t in (9.0, 9.5, 10.0, 10.6): frame(t, ["START"], back=True)
check("mapper: hold View+Menu quits (escape always works)", quit_)
# mouse/touch hit test: tapping the cross button
cx, cy = mp.FRONT_ITEMS["cross"]["c"]; M.view = "front"
check("mapper: hit test", M.hit(cx, cy) == "cross" and M.hit(*mp.REAR_ITEMS["rear_ll"]["c"]) in (None, "front_bl", "left_stick") )
M.text.close(); sdl2.SDL_Quit()
print("v0.5 mapping: %d checks passed" % len(ok))
