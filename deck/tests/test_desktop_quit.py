#!/usr/bin/env python3
"""B in Steam Deck Desktop Mode must not close Vita Link.

Steam's desktop layout turns the physical B button into the Escape key. An early
build quit on Escape whenever no gamepad was open, which is exactly that case.
Escape never quits now. The window close and the View+Start hold still do.

From deck/:  SDL_VIDEODRIVER=dummy python3 tests/test_desktop_quit.py

Not run on a real Deck. This checks the key path only.
"""
import argparse, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DECK = os.path.dirname(HERE)
sys.path.insert(0, DECK)
sys.path.insert(0, os.path.join(DECK, "vendor"))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import warnings
warnings.filterwarnings("ignore")
import sdl2
import vitalink_app as app

ok = []


def check(name, cond, info=""):
    assert cond, "%s FAILED %s" % (name, info)
    ok.append(name)


BTN = {}
sdl2.SDL_GameControllerGetButton = lambda pad, b: 1 if BTN.get(b) else 0
sdl2.SDL_GameControllerGetAxis = lambda pad, a: 0
sdl2.SDL_GameControllerPath = lambda pad: b"/dev/input/event3"
sdl2.SDL_GameControllerGetVendor = lambda pad: 0x28DE
sdl2.SDL_GameControllerGetProduct = lambda pad: 0x1205
sdl2.SDL_GameControllerName = lambda pad: b"Steam Deck Controller"
sdl2.SDL_SetTextureScaleMode = lambda *a, **k: 0


def make_app():
    args = argparse.Namespace(
        conf={"MAPPING": "off"}, profile=None, mapping=None, log=False, log_file="/dev/null",
        host="127.0.0.1", port=1, dry_run=True, stick_hz=30, stick_step=2, controls="wifi",
        vita_screen="on", smooth=False, fullscreen=False, deadzone=0.15, anti_deadzone=0.0,
        stick_outer=1.0, mouse_gain=0.08, touchscreen="front", mouse="touch", wifi_saver=False,
        capture=(960, 544), fps=60, audio=False, video_remember=False,
    )
    application = app.App(args)
    application.pad = None
    return application


def key(sym, repeat=0):
    event = sdl2.SDL_Event()
    event.type = sdl2.SDL_KEYDOWN
    event.key.repeat = repeat
    event.key.keysym.sym = sym
    return event


app_ = make_app()
app_.handle_event(key(sdl2.SDLK_ESCAPE), 1.0)
check("Escape with no pad does not quit (Desktop Mode B)", app_.running)
app_.handle_event(key(sdl2.SDLK_ESCAPE, repeat=1), 1.1)
check("a repeated Escape does not quit", app_.running)

app_.pad = object()
app_.handle_event(key(sdl2.SDLK_ESCAPE), 1.2)
check("Escape with a pad open does not quit", app_.running)

app_.handle_event(key(sdl2.SDLK_q), 1.3)
check("Q does not quit (it is Vita L)", app_.running)

BTN[sdl2.SDL_CONTROLLER_BUTTON_B] = 1
desired = app_.build_desired(2.0)
check("gamepad B is Circle and does not quit", desired.get("btn:circle") is True and app_.running, desired)

# The deliberate quits stay.
quit_ev = sdl2.SDL_Event()
quit_ev.type = sdl2.SDL_QUIT
app_.handle_event(quit_ev, 3.0)
check("closing the window still quits", app_.running is False)

held = make_app()
held.pad = object()
BTN.clear()
BTN[sdl2.SDL_CONTROLLER_BUTTON_BACK] = 1
BTN[sdl2.SDL_CONTROLLER_BUTTON_START] = 1
held.build_desired(10.0)
check("View+Start under 1.5 s stays open", held.running)
held.build_desired(11.6)
check("View+Start held 1.5 s still quits", held.running is False)


class Mapper:
    def __init__(self):
        self.keys = []
    def handle_event(self, event):
        self.keys.append(event.key.keysym.sym)


mapped = make_app()
mapped.mapper = Mapper()
mapped.handle_event(key(sdl2.SDLK_ESCAPE), 4.0)
check("Escape in the mapper does not quit the app", mapped.running and mapped.mapper.keys == [sdl2.SDLK_ESCAPE])

src = open(os.path.join(DECK, "vitalink_app.py"), encoding="utf-8").read()
check("the quit hint no longer tells you to press Escape",
      "HOLD SELECT+START 1.5S = EXIT" in src and "F11 ESC" not in src)

print("desktop quit: %d checks passed" % len(ok))
