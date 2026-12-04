"""Headless render of the visual mapper to PNG (no Deck, no Vita, no display needed).
usage: python3 tests/render_mapper.py OUTDIR   (run from deck/)"""
import os, sys
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
sys.path.insert(0, os.getcwd()); sys.path.insert(0, os.path.join(os.getcwd(), "vendor"))
import warnings; warnings.filterwarnings("ignore")
import ctypes, sdl2, sdl2.sdlimage as img
import vitalink_app as app
import vitalink_mapping as vm
import vitalink_mapper as mp

def shoot(mapper, path, now=1.0):
    mapper.render(now)
    surf = sdl2.SDL_CreateRGBSurfaceWithFormat(0, mp.W, mp.H, 32, sdl2.SDL_PIXELFORMAT_ARGB8888)
    sdl2.SDL_RenderReadPixels(mapper.ren, None, sdl2.SDL_PIXELFORMAT_ARGB8888, surf.contents.pixels, surf.contents.pitch)
    img.IMG_SavePNG(surf, path.encode()); sdl2.SDL_FreeSurface(surf); print("wrote", path)

def main(out):
    os.makedirs(out, exist_ok=True)
    assert sdl2.SDL_Init(sdl2.SDL_INIT_VIDEO) == 0, sdl2.SDL_GetError()
    win = sdl2.SDL_CreateWindow(b"m", 0, 0, mp.W, mp.H, sdl2.SDL_WINDOW_HIDDEN)
    ren = sdl2.SDL_CreateRenderer(win, -1, sdl2.SDL_RENDERER_SOFTWARE)
    conf = app.read_conf(os.path.join(os.getcwd(), "vitalink.conf.example"))
    spec = app.merged_spec(conf, None)[1]
    prof = vm.Profile.from_spec(spec, name="default", based_on="default")
    ed = vm.Editor(prof)
    ctx = {"get_pad": lambda: None, "stick_value": lambda x, y: app.stick_value(x, y, 0.15),
           "save": lambda p: "/tmp/x.json", "close": lambda: None, "video_tex": lambda: None,
           "fallback_draw": app.draw_text, "quit": lambda: None, "stick_params": lambda: (0.15, 0.0, 1.0)}
    m = mp.Mapper(ren, ed, ctx)
    m.fake_pad = {"on": [], "sticks": {}}
    m.focus = "cross"; shoot(m, os.path.join(out, "mapper-front.png"))
    # live: pressing A and pushing the left stick down; focus on the left stick
    m.fake_pad = {"on": ["A"], "sticks": {"LEFT_STICK": (0.0, 1.0)}}
    m.focus = "left_stick"; shoot(m, os.path.join(out, "mapper-live.png"))
    # inspect mode: stick part way, deadzone ring, raw and sent values
    m.fake_pad = {"on": [], "sticks": {"LEFT_STICK": (0.35, 0.55)}}
    shoot(m, os.path.join(out, "mapper-inspect.png"))
    m.fake_pad = {"on": [], "sticks": {}}
    ed.clear("triangle"); ed.clear("rear_ll")
    m.view = "rear"; m.focus = "rear_ll"; shoot(m, os.path.join(out, "mapper-rear-unmapped.png"))
    m.view = "front"; m.focus = "triangle"; m.capture = {"target": "triangle", "until": 3.5, "armed": True}
    shoot(m, os.path.join(out, "mapper-capture.png"))
    m.capture = None; ed.set_option("touchscreen", "rear"); m.view = "rear"; m.focus = "opt_touch"
    shoot(m, os.path.join(out, "mapper-rear-touchscreen.png"))
    m.text.close(); sdl2.SDL_DestroyRenderer(ren); sdl2.SDL_DestroyWindow(win); sdl2.SDL_Quit()

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/mapper-shots")
