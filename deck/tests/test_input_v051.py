#!/usr/bin/env python3
"""v0.5.1: Steam Deck full-down stick wrap (LBP 'down'), input trace, mapper inspect mode.
Headless: SDL_VIDEODRIVER=dummy python3 tests/test_input_v051.py (from deck/)."""
import argparse, os, sys, tempfile
sys.path.insert(0, os.getcwd()); sys.path.insert(0, os.path.join(os.getcwd(), "vendor"))
import warnings; warnings.filterwarnings("ignore")
import sdl2
import vitalink_app as app
import vitalink_mapping as vm
import vitalink_usbinput as usbin

ok = []
def check(name, cond, info=""):
    if not cond:
        print("FAIL", name, info); sys.exit(1)
    ok.append(name)

LY, RY, LX = sdl2.SDL_CONTROLLER_AXIS_LEFTY, sdl2.SDL_CONTROLLER_AXIS_RIGHTY, sdl2.SDL_CONTROLLER_AXIS_LEFTX

# ---------------------------------------------------------------- 1. the wrap itself
# SDL's HIDAPI Steam Deck driver passes -raw (int16) to a Sint16: raw -32768 (full down) -> -32768.
def sdl_deck_y(raw):
    v = (-raw) & 0xFFFF
    return v - 0x10000 if v >= 0x8000 else v
check("model: raw full down wraps to SDL -32768 (= full up)", sdl_deck_y(-32768) == -32768)
check("model: raw full up is fine", sdl_deck_y(32767) == -32767)
check("model: -32768 only ever comes from the wrap", all(sdl_deck_y(r) != -32768 for r in range(-32767, 32768, 7)))
check("unwrap -32768 -> 32767", app.deck_y_unwrap(-32768) == 32767)
check("unwrap leaves everything else", all(app.deck_y_unwrap(v) == v for v in (-32767, -1, 0, 1, 32767, -20000)))
sv = lambda x, y: app.stick_value(x, y, 0.15)
check("before the fix: wrapped full down reached the Vita as full UP", sv(0, -32768) == (128, 0))
check("after the fix: full down -> Vita Y 255", sv(0, app.deck_y_unwrap(sdl_deck_y(-32768))) == (128, 255))
# every raw position on the down half now maps to Y >= 128, monotonic
prev = 128; mono = True
for raw in range(0, -32769, -64):
    v = sv(0, app.deck_y_unwrap(sdl_deck_y(raw)))
    y = v[1] if v else 128
    if y < prev: mono = False
    prev = y
check("down sweep is monotonic all the way to 255", mono and prev == 255, prev)

# ---------------------------------------------------------------- 2. the app's real path
BTN, AX = {}, {}
sdl2.SDL_GameControllerGetButton = lambda pad, b: 1 if BTN.get(b) else 0
sdl2.SDL_GameControllerGetAxis = lambda pad, a: AX.get(a, 0)
IDS = {"v": (0x28DE, 0x1205), "name": b"Steam Deck Controller", "path": b"/dev/hidraw3"}
sdl2.SDL_GameControllerPath = lambda pad: IDS["path"]
sdl2.SDL_GameControllerGetVendor = lambda pad: IDS["v"][0]
sdl2.SDL_GameControllerGetProduct = lambda pad: IDS["v"][1]
sdl2.SDL_GameControllerName = lambda pad: IDS["name"]
trace_path = os.path.join(tempfile.mkdtemp(), "trace.log")
def make_app(**kw):
    a = argparse.Namespace(conf={"MAPPING": "off"}, profile=None, mapping=None, log=False, log_file="/dev/null", host="127.0.0.1",
                           port=1, dry_run=True, stick_hz=30, stick_step=2, controls="wifi", vita_screen="on", smooth=False,
                           fullscreen=False, deadzone=0.15, anti_deadzone=0.0, stick_outer=1.0, mouse_gain=0.08,
                           touchscreen="front", mouse="touch", wifi_saver=False, capture=(960, 544), fps=60, audio=False)
    for k, v in kw.items(): setattr(a, k, v)
    x = app.App(a); x.pad = object(); return x
A = make_app(trace_input=True, trace_file=trace_path)
AX[LY] = 20000; A.build_desired(0.9)
AX[LY] = -32768
check("Deck pad: wrapped full down -> Vita left stick DOWN", A.build_desired(1.0).get("stick:left-stick") == (128, 255), A.build_desired(1.0))
AX[LY] = -32767
check("Deck pad: full up still up", A.build_desired(1.1).get("stick:left-stick") == (128, 0))
AX.clear(); AX[RY] = 30000; A.build_desired(1.15); AX[RY] = -32768
check("Deck pad: right stick full down too", A.build_desired(1.2).get("stick:right-stick") == (128, 255))
AX.clear(); AX[LX] = -32768
check("X axes are not touched (full left stays left)", A.build_desired(1.3).get("stick:left-stick") == (0, 128))
# another pad (an Xbox pad): -32768 is a real full up
IDS["v"] = (0x045E, 0x028E); IDS["name"] = b"Xbox 360 Controller"; IDS["path"] = b"/dev/input/event9"
B = make_app(); AX.clear(); AX[LY] = -32768
check("other pads: -32768 stays full up", B.build_desired(2.0).get("stick:left-stick") == (128, 0))
# Game Mode: Steam's virtual pad, renamed by SDL to "Steam Deck Controller" 28de:1205, but evdev (the maintainer's case)
IDS["v"] = (0x28DE, 0x1205); IDS["name"] = b"Steam Deck Controller"; IDS["path"] = b"/dev/input/event12"
G = make_app()
check("Steam virtual pad (evdev) is not unwrapped", G.pad_wraps() is False)
AX.clear()
for i, y in enumerate((-8000, -20000, -32768, -32768, -32768)):
    AX[LY] = y; d = G.build_desired(2.1 + i * 0.01)
check("virtual pad: full UP sends 0 and stays up while held (no 'held down')", d.get("stick:left-stick") == (128, 0), d)
AX[LY] = 0; check("virtual pad: release -> centre (nothing latched)", "stick:left-stick" not in G.build_desired(2.2))
AX[LY] = 32767; check("virtual pad: full DOWN sends 255", G.build_desired(2.3).get("stick:left-stick") == (128, 255))
AX[LY] = 0; G.build_desired(2.31)
AX[LY] = -32768; check("virtual pad: flick straight to full up from centre is up", G.build_desired(2.32).get("stick:left-stick") == (128, 0))
# HIDAPI Deck pad: the wrap is undone only from the down side, and never latches
IDS["path"] = b"/dev/hidraw3"
H = make_app(); check("HIDAPI Deck pad is unwrapped", H.pad_wraps() is True)
seq = [(10000, 128 + 1), (30000, None), (-32768, 255), (-32768, 255), (12000, None), (0, 128), (-20000, None), (-32767, 0)]
for i, (y, want) in enumerate(seq):
    AX[LY] = y; v = H.build_desired(3.5 + i * 0.01).get("stick:left-stick")
    if want == 255: check("HIDAPI: wrapped edge after the down side -> 255 (step %d)" % i, v == (128, 255), v)
    if want == 0: check("HIDAPI: full up -> 0", v == (128, 0), v)
    if want == 128: check("HIDAPI: centre after full down -> released", v is None, v)
AX[LY] = -30000; H.build_desired(3.7); AX[LY] = -32768
check("HIDAPI: -32768 straight after the up side stays up (no misfire)", H.build_desired(3.71).get("stick:left-stick") == (128, 0))
AX.clear()
# no hotkey or mapping eats stick down, even with View held
AX.clear(); AX[LY] = 32767; A.build_desired(2.9); AX[LY] = -32768; BTN[sdl2.SDL_CONTROLLER_BUTTON_BACK] = 1
check("View held: stick down still reaches the Vita", A.build_desired(3.0).get("stick:left-stick") == (128, 255))
BTN.clear(); A.build_desired(3.1)
# trace + overlay line
AX.clear(); AX[LY] = -32768; BTN[sdl2.SDL_CONTROLLER_BUTTON_A] = 1
A.build_desired(4.0)
check("overlay line shows what is sent", A.input_line.startswith("SENT L 128,255") and "cross" in A.input_line, A.input_line)
AX.clear(); BTN.clear(); A.build_desired(4.1); A.build_desired(4.2)
A.trace.f.flush()
lines = [l for l in open(trace_path) if "raw L" in l]
check("trace logs each change once", len(lines) >= 2 and "sent L 128,255" in lines[-2] and "btn cross" in lines[-2], lines[-3:])
check("trace does not repeat an unchanged state", sum(1 for l in lines if "sent L --      R --      | btn - | touch -" in l) == 1, lines)

# ---------------------------------------------------------------- 3. mapper: inspect, not bind
import vitalink_mapper as mp
sdl2.SDL_Init(sdl2.SDL_INIT_VIDEO)
win = sdl2.SDL_CreateWindow(b"t", 0, 0, mp.W, mp.H, sdl2.SDL_WINDOW_HIDDEN)
ren = sdl2.SDL_CreateRenderer(win, -1, sdl2.SDL_RENDERER_SOFTWARE)
ed = vm.Editor(app.profile_for_editing({}))
ctx = {"get_pad": lambda: None, "stick_value": lambda x, y: app.stick_value(x, y, 0.15), "save": lambda p: "/tmp/t.json",
       "close": lambda: None, "video_tex": lambda: None, "fallback_draw": app.draw_text, "quit": lambda: None,
       "stick_params": lambda: (0.15, 0.0, 1.0)}
M = mp.Mapper(ren, ed, ctx)
def frame(t, on=(), sticks=None, back=False):
    M.fake_pad = {"on": list(on), "sticks": sticks or {}, "back": back}; M.tick(t); M.render(t)
frame(0.0)
sx, sy = mp.FRONT_ITEMS["left_stick"]["c"]
M.click(sx, sy)
check("tap on the left stick selects it", M.focus == "left_stick")
check("tap does not start binding", M.capture is None)
for i, (x, y) in enumerate(((0, 1), (0, -1), (1, 0), (-1, 0), (0.7, 0.7))):
    frame(0.1 + i * 0.2, sticks={"LEFT_STICK": (x, y)})
check("pushing the inspected stick never moves the selection", M.focus == "left_stick" and M.capture is None)
frame(1.5, sticks={"RIGHT_STICK": (0, 1)})
check("the other stick does not navigate either", M.focus == "left_stick")
raw = mp.PadSnapshot(fake={"sticks": {"LEFT_STICK": (0.0, 1.0)}})
rx, ry, val = M.stick_readout(raw, "LEFT_STICK")
check("inspector shows raw and sent values", (rx, ry) == (0, 32767) and val == (128, 255), (rx, ry, val))
rx, ry, val = M.stick_readout(mp.PadSnapshot(fake={"sticks": {"LEFT_STICK": (0.0, 0.1)}}), "LEFT_STICK")
check("inside the deadzone nothing is sent", val is None)
frame(1.6); frame(1.7, ["DPAD_RIGHT"])
check("D-pad moves the selection", M.focus != "left_stick")
M.focus = "left_stick"; frame(2.0)
# explicit A starts binding, B tap cancels
frame(2.1, ["A"]); check("A starts binding", M.capture and M.capture["target"] == "left_stick")
frame(2.2); frame(2.3, ["B"]); frame(2.4)
check("B tap cancels", M.capture is None and ed.profile.bindings["left_stick"] == ["LEFT_STICK"])
# the panel's Bind button (touch)
bx1, by1, bx2, by2 = mp.BIND_BUTTON
frame(2.5); M.click((bx1 + bx2) // 2, (by1 + by2) // 2)
check("Bind button starts binding the selected input", M.capture and M.capture["target"] == "left_stick")
frame(2.6); frame(2.7, back=True); frame(2.8)
check("View cancels", M.capture is None)
# a button target: hold B 1 s binds Deck B itself
M.focus = "triangle"; frame(3.0); frame(3.1, ["A"]); frame(3.2)
for t in (3.3, 3.8, 4.4): frame(t, ["B"])
check("hold B binds B", ed.profile.bindings["triangle"] == ["B"] and M.capture is None, ed.profile.bindings["triangle"])
# STICK_RANGE_CAP (off by default): clamps every sent stick byte, shown on the SENT line
check("cap parse 2-253", app.parse_stick_cap("2-253") == (2, 253))
check("cap off/empty/invalid -> None", all(app.parse_stick_cap(t) is None for t in ("", "off", "0", "abc", "200-100", "130-200", "0-128")))
check("cap_stick clamps both ends, passes deadzone", app.cap_stick((0, 255), (2, 253)) == (2, 253) and app.cap_stick(None, (2, 253)) is None)
IDS["path"] = b"/dev/input/event12"
C0 = make_app(); AX.clear(); AX[LY] = 32767
check("no cap by default: full down 255", C0.build_desired(5.0).get("stick:left-stick") == (128, 255))
C = make_app(stick_cap=(2, 253)); AX.clear(); AX[LY] = 32767
check("cap: full down -> 253", C.build_desired(5.1).get("stick:left-stick") == (128, 253))
AX[LY] = -32768
check("cap: full up -> 2", C.build_desired(5.2).get("stick:left-stick") == (128, 2))
check("cap shown on the SENT line", "CAP 2-253" in C.input_line, C.input_line)
AX[LY] = 0; AX[LX] = -32768
check("cap: full left -> 2 (X too)", C.build_desired(5.3).get("stick:left-stick") == (2, 128))
AX.clear(); AX[LY] = 16000
mid = C.build_desired(5.4).get("stick:left-stick")
check("cap leaves mid values alone", mid == C0.build_desired(5.4).get("stick:left-stick"), (mid,))
AX.clear()
M.text.close(); sdl2.SDL_Quit()
print("v0.5.1 input: %d checks passed" % len(ok))
