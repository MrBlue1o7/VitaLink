#!/usr/bin/env python3
"""Pins the Steam Deck behavior that later desktop work must not change.

Covers, from deck/:
  SDL_VIDEODRIVER=dummy python3 tests/test_deck_pins.py

  * View (the Back button) is the hotkey button. A tap sends Vita Select.
    While it is held, the Select combos run and those buttons are not sent
    to the Vita. Hold View+Start for 1.5 s to quit.
  * Only the first game controller is opened.
  * The Deck's two trackpads share the rear touch panel: touchpad 0 is the
    left half, any other index is the right half.
  * run-lsfg.sh is still the frame-generation launcher. Its full behavior
    is pinned by tests/test_lsfg_launcher.py (CI runs that file too).
  * install-deck.sh still keeps settings. That run is tests/test_installer_settings.py.

Gamepad B never quits by itself. Escape, when a pad is already open, does not
quit either (Steam's desktop layout can turn B into the Escape key).
"""
import argparse, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DECK = os.path.dirname(HERE)
sys.path.insert(0, DECK)
sys.path.insert(0, os.path.join(DECK, "vendor"))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import warnings
warnings.filterwarnings("ignore")
# These pins are Deck behavior. Tell the platform gate this is SteamOS so
# View+R1 still shows the release message, as it does on a Deck with Mirror hidden.
_steamos = tempfile.NamedTemporaryFile("w", delete=False, prefix="vitalink-os-")
_steamos.write("NAME=SteamOS\nID=steamos\n")
_steamos.close()
os.environ["VITALINK_OS_RELEASE"] = _steamos.name
import sdl2
import vitalink_app as app

ok = []


def check(name, cond, info=""):
    if not cond:
        print("FAIL", name, info)
        sys.exit(1)
    ok.append(name)


# SDL calls that need a real texture must not crash this headless pin.
sdl2.SDL_SetTextureScaleMode = lambda *a, **k: 0

BTN, AX = {}, {}
sdl2.SDL_GameControllerGetButton = lambda pad, b: 1 if BTN.get(b) else 0
sdl2.SDL_GameControllerGetAxis = lambda pad, a: AX.get(a, 0)
sdl2.SDL_GameControllerPath = lambda pad: b"/dev/input/event5"
sdl2.SDL_GameControllerGetVendor = lambda pad: 0x045E
sdl2.SDL_GameControllerGetProduct = lambda pad: 0x028E
sdl2.SDL_GameControllerName = lambda pad: b"Pin Pad"

BACK = sdl2.SDL_CONTROLLER_BUTTON_BACK
B = sdl2.SDL_CONTROLLER_BUTTON_B
A = sdl2.SDL_CONTROLLER_BUTTON_A
X = sdl2.SDL_CONTROLLER_BUTTON_X
Y = sdl2.SDL_CONTROLLER_BUTTON_Y
START = sdl2.SDL_CONTROLLER_BUTTON_START
LB = sdl2.SDL_CONTROLLER_BUTTON_LEFTSHOULDER
RB = sdl2.SDL_CONTROLLER_BUTTON_RIGHTSHOULDER
DOWN = sdl2.SDL_CONTROLLER_BUTTON_DPAD_DOWN
UP = sdl2.SDL_CONTROLLER_BUTTON_DPAD_UP
LEFT = sdl2.SDL_CONTROLLER_BUTTON_DPAD_LEFT
RIGHT = sdl2.SDL_CONTROLLER_BUTTON_DPAD_RIGHT


def make_app():
    args = argparse.Namespace(
        conf={"MAPPING": "off"}, profile=None, mapping=None, log=False, log_file="/dev/null",
        host="127.0.0.1", port=1, dry_run=True, stick_hz=30, stick_step=2, controls="wifi",
        vita_screen="on", smooth=False, fullscreen=False, deadzone=0.15, anti_deadzone=0.0,
        stick_outer=1.0, mouse_gain=0.08, touchscreen="front", mouse="touch", wifi_saver=False,
        capture=(960, 544), fps=60, audio=False, video_remember=False, experimental_mirror=False,
    )
    application = app.App(args)
    application.pad = object()
    return application


def fresh():
    BTN.clear()
    AX.clear()
    return make_app()


def press(*buttons):
    BTN.clear()
    for b in buttons:
        BTN[b] = 1


# ---------------------------------------------------------------- 1. View first, then Select combos
pad = fresh()
press(A)
d = pad.build_desired(1.0)
check("A alone is Cross, and the app stays open", d.get("btn:cross") is True and pad.running, d)

pad = fresh()
press(B)
d = pad.build_desired(1.0)
check("B alone is Circle and does not quit", d.get("btn:circle") is True and pad.running, d)

pad = fresh()
press(BACK)
d = pad.build_desired(1.0)
check("View held does not send Select yet", "btn:select" not in d and pad.running)
press()
d = pad.build_desired(1.1)
check("View tap (release, no combo) sends Vita Select", d.get("btn:select") is True, d)

pad = fresh()
press(BACK)
pad.build_desired(2.0)
press(BACK, Y)
before = pad.overlay
d = pad.build_desired(2.1)
check("View+Y toggles the overlay and is not Triangle", pad.overlay != before and "btn:triangle" not in d and pad.sel_combo)
press()
d = pad.build_desired(2.3)
check("a combo swallows the Select tap", "btn:select" not in d, d)

pad = fresh()
press(BACK)
pad.build_desired(3.0)
press(BACK, X)
d = pad.build_desired(3.1)
check("View+X is the PS button, not Square", d.get("btn:ps") is True and "btn:square" not in d, d)

pad = fresh()
press(BACK)
pad.build_desired(4.0)
press(BACK, A)
was = pad.smooth
d = pad.build_desired(4.1)
check("View+A flips scaling and is not Cross", pad.smooth != was and "btn:cross" not in d)

pad = fresh()
press(BACK)
pad.build_desired(5.0)
press(BACK, B)
d = pad.build_desired(5.1)
check("View+B cycles the video mode and does not quit",
      pad.running and pad.a.capture == (864, 488) and pad.a.fps == 60 and "btn:circle" not in d, (pad.a.capture, d))

pad = fresh()
press(BACK)
pad.build_desired(6.0)
press(BACK, DOWN)
d = pad.build_desired(6.1)
check("View+Down toggles the Vita screen and is not D-pad Down",
      pad.screen.want_off and "btn:down" not in d and pad.running)

pad = fresh()
press(BACK)
pad.build_desired(7.0)
press(BACK, LEFT)
d = pad.build_desired(7.1)
check("View+Left flips the touchscreen target and is not D-pad Left",
      pad.options["touchscreen"] == "rear" and "btn:left" not in d)

pad = fresh()
press(BACK)
pad.build_desired(8.0)
press(BACK, RB)
d = pad.build_desired(8.1)
check("View+R1 is the Mirror hotkey and is not Vita R",
      "ISN'T IN THIS RELEASE" in pad.toast and "btn:r1" not in d and pad.running, pad.toast)

pad = fresh()
press(BACK)
pad.build_desired(9.0)
press(BACK, RIGHT)
d = pad.build_desired(9.1)
check("View+Right opens the doctor and is not D-pad Right",
      pad.doctor and "btn:right" not in d and pad.running, pad.doctor)

# View+Up opens the real mapper. It needs a renderer; the window stays hidden.
sdl2.SDL_Init(sdl2.SDL_INIT_VIDEO)
win = sdl2.SDL_CreateWindow(b"pin", 0, 0, 320, 240, sdl2.SDL_WINDOW_HIDDEN)
ren = sdl2.SDL_CreateRenderer(win, -1, sdl2.SDL_RENDERER_SOFTWARE)
pad = fresh()
pad.ren = ren
press(BACK)
pad.build_desired(10.0)
press(BACK, UP)
d = pad.build_desired(10.1)
check("View+Up opens the mapper and sends nothing that frame", pad.mapper is not None and d == {}, d)
if pad.mapper is not None:
    pad.mapper.text.close()

pad = fresh()
press(BACK, LB)
d = pad.build_desired(11.0)
check("View does not swallow L1 (it is not a Select combo)", d.get("btn:l1") is True and pad.running, d)

pad = fresh()
press(BACK, START)
pad.build_desired(20.0)
check("View+Start held under 1.5 s does not quit", pad.running and "btn:start" not in pad.build_desired(21.0))
pad.build_desired(21.6)
check("View+Start held 1.5 s quits", pad.running is False)

# Escape is ignored while a pad is open. Steam Desktop can map B to Escape.
pad = fresh()
ev = sdl2.SDL_Event()
ev.type = sdl2.SDL_KEYDOWN
ev.key.repeat = 0
ev.key.keysym.sym = sdl2.SDLK_ESCAPE
pad.handle_event(ev, 30.0)
check("Escape does not quit while a pad is open", pad.running)

ev.type = sdl2.SDL_QUIT
pad.handle_event(ev, 30.1)
check("closing the window still quits", pad.running is False)

# ---------------------------------------------------------------- 2. one pad only
opened, closed = [], []
sdl2.SDL_NumJoysticks = lambda: 3
sdl2.SDL_IsGameController = lambda i: i == 1
sdl2.SDL_GameControllerOpen = lambda i: opened.append(i) or ("pad", i)
sdl2.SDL_GameControllerClose = lambda p: closed.append(p)

pad = fresh()
pad.pad = None
pad.open_first_pad()
check("open_first_pad opens the first game controller and stops", opened == [1] and pad.pad == ("pad", 1), opened)

added = sdl2.SDL_Event()
added.type = sdl2.SDL_CONTROLLERDEVICEADDED
added.cdevice.which = 2
pad.handle_event(added, 40.0)
check("a pad that arrives while one is open is ignored", opened == [1] and pad.pad == ("pad", 1))

removed = sdl2.SDL_Event()
removed.type = sdl2.SDL_CONTROLLERDEVICEREMOVED
pad.handle_event(removed, 41.0)
check("removing the open pad closes it and opens the first one again",
      closed == [("pad", 1)] and opened == [1, 1] and pad.pad == ("pad", 1), (closed, opened))

pad.pad = None
opened.clear()
pad.handle_event(added, 42.0)
check("with no pad open, the arriving device index is the one opened", pad.pad == ("pad", 2) and opened == [2], opened)

# ---------------------------------------------------------------- 3. Deck two-trackpad mapping (rear touch)
def touchpad(kind, index, x, y):
    event = sdl2.SDL_Event()
    event.type = kind
    event.ctouchpad.touchpad = index
    event.ctouchpad.x = float(x)
    event.ctouchpad.y = float(y)
    return event


pad = fresh()
pad.handle_event(touchpad(sdl2.SDL_CONTROLLERTOUCHPADDOWN, 0, 0.0, 0.0), 50.0)
check("left trackpad origin is the left edge of the rear panel", pad.trackpad[0] == (0, 0), pad.trackpad)
pad.handle_event(touchpad(sdl2.SDL_CONTROLLERTOUCHPADMOTION, 0, 1.0, 1.0), 50.1)
check("left trackpad far corner is the middle of the rear panel",
      pad.trackpad[0] == (app.TOUCH_W // 2, app.TOUCH_H), pad.trackpad[0])
pad.handle_event(touchpad(sdl2.SDL_CONTROLLERTOUCHPADDOWN, 1, 0.0, 0.0), 50.2)
check("right trackpad origin is the right half", pad.trackpad[1] == (app.TOUCH_W // 2, 0), pad.trackpad[1])
pad.handle_event(touchpad(sdl2.SDL_CONTROLLERTOUCHPADMOTION, 1, 1.0, 1.0), 50.3)
check("right trackpad far corner is the far edge of the rear panel",
      pad.trackpad[1] == (app.TOUCH_W, app.TOUCH_H), pad.trackpad[1])
pad.handle_event(touchpad(sdl2.SDL_CONTROLLERTOUCHPADDOWN, 2, 0.0, 0.5), 50.4)
check("any touchpad other than 0 is the right half (Deck has two)",
      pad.trackpad[2][0] == app.TOUCH_W // 2, pad.trackpad[2])
BTN.clear()
AX.clear()
sent = pad.build_desired(50.5)
check("both trackpads down: one rear point, the first one pressed",
      sent.get("touch:rear-touch 3") == pad.trackpad[0], sent.get("touch:rear-touch 3"))
pad.mouse_rear = (3, 4)
sent = pad.build_desired(50.6)
check("a right-click rear touch wins over the trackpads", sent.get("touch:rear-touch 3") == (3, 4))
pad.mouse_rear = None
pad.handle_event(touchpad(sdl2.SDL_CONTROLLERTOUCHPADUP, 0, 0.0, 0.0), 50.7)
check("lifting a trackpad removes it", 0 not in pad.trackpad)
sent = pad.build_desired(50.8)
check("the remaining trackpad is the rear point", sent.get("touch:rear-touch 3") == pad.trackpad[1], sent)

# ---------------------------------------------------------------- 4. launcher pins (full LSFG behavior lives in test_lsfg_launcher.py)
lsfg = open(os.path.join(DECK, "run-lsfg.sh"), encoding="utf-8").read()
check("run-lsfg.sh still marks a real frame-generation run", "export VITALINK_LSFG=1" in lsfg)
check("run-lsfg.sh still starts the game when Decky is missing", "starting without frame generation" in lsfg)
check("the LSFG behavior pin is test_lsfg_launcher.py",
      os.path.isfile(os.path.join(HERE, "test_lsfg_launcher.py")))
run = open(os.path.join(DECK, "run-vitalink.sh"), encoding="utf-8").read()
check("fullscreen still follows ID=steamos in run-vitalink.sh",
      "ID=steamos" in run and "--fullscreen" in run)
ci = open(os.path.join(os.path.dirname(DECK), ".github", "workflows", "ci.yml"), encoding="utf-8").read()
check("CI still runs the LSFG launcher pin", "test_lsfg_launcher.py" in ci)
check("CI still runs this pin file", "test_deck_pins.py" in ci)

sdl2.SDL_Quit()
print("deck pins: %d checks passed" % len(ok))
