#!/usr/bin/env python3
"""Vita Link visual mapper (v0.5): a picture of the Vita, front and rear. Pick a Vita input,
press the Deck control that should drive it. A smaller Deck outline shows which control that is,
and lights up live while you press things. Drawn with SDL2 + SDL2_gfx + SDL2_ttf from the bundled
pysdl2-dll, inside the same window as the game, so it works in Game Mode and Desktop Mode alike.

Nothing reaches the Vita while the mapper is open (the app sends a neutral state).
Hold View(Select)+Menu(Start) for 1.5 s quits Vita Link from here too.
MIT licensed, like the rest of the Vita Link app.
"""
import ctypes, math, os, subprocess, time
import sdl2
import sdl2.sdlgfx as gfx
import vitalink_mapping as vm

W, H = 1280, 800
CAPTURE_S = 5.0
TRIGGER_THRESHOLD = 16000
STICK_CAPTURE = 0.6       # a stick must be pushed past 60% to be captured
B_HOLD_BIND = 1.0         # while binding: tap B = cancel, hold B this long = bind Deck B itself
BIND_BUTTON = (930, 590, 1250, 630)   # the panel's "Bind" button (touch / mouse)
COL = {
    "bg": (16, 18, 24), "body": (44, 48, 58), "body_edge": (90, 96, 112), "screen": (8, 10, 14),
    "ctrl": (70, 76, 92), "ctrl_edge": (140, 148, 168), "text": (235, 238, 245), "dim": (150, 156, 172),
    "focus": (90, 200, 255), "bound": (120, 140, 255), "unmapped": (255, 176, 60), "live": (110, 240, 140),
    "locked": (110, 114, 124), "panel": (28, 31, 40), "warn": (255, 176, 60), "ok": (120, 230, 150),
    "tag": (60, 70, 120),
}

# ------------------------------------------------------------------ text
class Text:
    """TTF text (system Noto/DejaVu via fontconfig) with the app's bitmap font as fallback."""

    def __init__(self, ren, fallback_draw):
        self.ren, self.fallback, self.cache, self.fonts, self.ttf = ren, fallback_draw, {}, {}, None
        path = os.environ.get("VITALINK_FONT") or self._find_font()
        if path:
            try:
                import sdl2.sdlttf as ttf
                if ttf.TTF_WasInit() or ttf.TTF_Init() == 0:
                    self.ttf, self.path = ttf, path
            except Exception:
                self.ttf = None

    @staticmethod
    def _find_font():
        try:
            p = subprocess.run(["fc-match", "-f", "%{file}", "sans:bold"], capture_output=True, text=True, timeout=2).stdout.strip()
            if p and os.path.exists(p): return p
        except Exception:
            pass
        for p in ("/usr/share/fonts/noto/NotoSans-Bold.ttf", "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
            if os.path.exists(p): return p
        return None

    def _font(self, size):
        if size not in self.fonts:
            self.fonts[size] = self.ttf.TTF_OpenFont(self.path.encode(), size)
        return self.fonts[size]

    def size(self, s, size):
        if self.ttf and self._font(size):
            w, h = ctypes.c_int(), ctypes.c_int()
            self.ttf.TTF_SizeUTF8(self._font(size), s.encode(), ctypes.byref(w), ctypes.byref(h))
            return w.value, h.value
        sc = max(1, size // 7)
        return len(s) * 4 * sc, 5 * sc

    def draw(self, x, y, s, size=18, color=COL["text"], align="left"):
        if not s: return 0
        w, h = self.size(s, size)
        if align == "center": x -= w // 2
        elif align == "right": x -= w
        if self.ttf and self._font(size):
            key = (s, size, color)
            tex = self.cache.get(key)
            if tex is None:
                surf = self.ttf.TTF_RenderUTF8_Blended(self._font(size), s.encode(), sdl2.SDL_Color(*color, 255))
                if not surf: return w
                tex = (sdl2.SDL_CreateTextureFromSurface(self.ren, surf), surf.contents.w, surf.contents.h)
                sdl2.SDL_FreeSurface(surf)
                if len(self.cache) > 600:
                    for t in self.cache.values(): sdl2.SDL_DestroyTexture(t[0])
                    self.cache.clear()
                self.cache[key] = tex
            sdl2.SDL_RenderCopy(self.ren, tex[0], None, sdl2.SDL_Rect(int(x), int(y), tex[1], tex[2]))
        else:
            self.fallback(self.ren, int(x), int(y), s, max(1, size // 7), color)
        return w

    def close(self):
        for t in self.cache.values(): sdl2.SDL_DestroyTexture(t[0])
        self.cache.clear()
        if self.ttf:
            for f in self.fonts.values():
                if f: self.ttf.TTF_CloseFont(f)


# ------------------------------------------------------------------ geometry (schematic, not to scale)
# Vita picture, front view. Coordinates are in the 1280x800 mapper canvas.
BODY = (60, 130, 870, 530)
SCREEN = (245, 186, 685, 436)     # 440x250, the 960x544 aspect
REARPAD = (215, 178, 715, 470)
def _btn(cx, cy, r, shape="circle"): return {"c": (cx, cy), "r": r, "shape": shape}
FRONT_ITEMS = {
    "l1": _btn(175, 121, 0, ("rect", 95, 112, 255, 130)), "r1": _btn(755, 121, 0, ("rect", 675, 112, 835, 130)),
    "up": _btn(160, 205, 16, "square"), "down": _btn(160, 275, 16, "square"),
    "left": _btn(125, 240, 16, "square"), "right": _btn(195, 240, 16, "square"),
    "triangle": _btn(770, 205, 17), "circle": _btn(805, 240, 17), "cross": _btn(770, 275, 17), "square": _btn(735, 240, 17),
    "left_stick": _btn(185, 355, 34, "stick"), "right_stick": _btn(745, 355, 34, "stick"),
    "ps": _btn(130, 460, 15), "select": _btn(735, 462, 0, ("rect", 712, 454, 758, 470)),
    "start": _btn(800, 462, 0, ("rect", 777, 454, 823, 470)),
}
_gx = [SCREEN[0] + (SCREEN[2] - SCREEN[0]) * f // 6 for f in (1, 3, 5)]
_gy = [SCREEN[1] + (SCREEN[3] - SCREEN[1]) * f // 6 for f in (1, 3, 5)]
for _k, (_x, _y) in vm.FRONT_GRID.items():
    FRONT_ITEMS[_k] = _btn(_gx[[320, 960, 1600].index(_x)], _gy[[181, 544, 906].index(_y)], 22, "zone")
FRONT_ITEMS["opt_touch"] = _btn(465, 500, 0, ("rect", 330, 486, 600, 516))
_mx, _my = (REARPAD[0] + REARPAD[2]) // 2, (REARPAD[1] + REARPAD[3]) // 2
REAR_ITEMS = {
    "l1": FRONT_ITEMS["l1"], "r1": FRONT_ITEMS["r1"],
    "rear_ul": _btn(0, 0, 0, ("rect", REARPAD[0] + 6, REARPAD[1] + 6, _mx - 3, _my - 3)),
    "rear_ur": _btn(0, 0, 0, ("rect", _mx + 3, REARPAD[1] + 6, REARPAD[2] - 6, _my - 3)),
    "rear_ll": _btn(0, 0, 0, ("rect", REARPAD[0] + 6, _my + 3, _mx - 3, REARPAD[3] - 6)),
    "rear_lr": _btn(0, 0, 0, ("rect", _mx + 3, _my + 3, REARPAD[2] - 6, REARPAD[3] - 6)),
    "motion": _btn(0, 0, 0, ("rect", 95, 300, 195, 360)),
    "opt_touch": _btn(0, 0, 0, ("rect", 330, 486, 600, 516)),
}
for _it in list(FRONT_ITEMS.values()) + list(REAR_ITEMS.values()):
    if isinstance(_it["shape"], tuple):
        _, x1, y1, x2, y2 = _it["shape"]; _it["c"] = ((x1 + x2) // 2, (y1 + y2) // 2)
OPTION_LABEL = {"opt_touch": "Deck touchscreen"}
SHORT = {"DPAD_UP": "D-Up", "DPAD_DOWN": "D-Down", "DPAD_LEFT": "D-Left", "DPAD_RIGHT": "D-Right",
         "LEFT_STICK": "L-Stick", "RIGHT_STICK": "R-Stick"}
def short(src):
    return SHORT.get(src) or vm.deck_label(src)
PS_COL = {"triangle": (70, 205, 165), "circle": (235, 95, 105), "cross": (120, 160, 245), "square": (225, 135, 205)}
# where each Vita input's Deck tag goes (offset from its centre), front view
TAG_AT = {"l1": (0, -34), "r1": (0, -34), "up": (0, -46), "down": (0, 24), "left": (-56, -10), "right": (56, -10),
          "triangle": (0, -50), "cross": (0, 25), "square": (-50, -10), "circle": (50, -10),
          "left_stick": (0, 42), "right_stick": (0, 42), "ps": (0, 20), "select": (-8, 14), "start": (12, 14)}

# Deck outline (secondary reference), schematic.
DECK = (930, 92, 1250, 252)
DECK_ITEMS = {
    "LT": (968, 96, 1010, 104), "LB": (968, 106, 1016, 114), "RT": (1170, 96, 1212, 104), "RB": (1164, 106, 1212, 114),
    "DPAD_UP": (962, 140, 974, 152), "DPAD_DOWN": (962, 164, 974, 176), "DPAD_LEFT": (950, 152, 962, 164),
    "DPAD_RIGHT": (974, 152, 986, 164), "LEFT_STICK": (985, 126, 1007, 148), "RIGHT_STICK": (1173, 126, 1195, 148),
    "Y": (1214, 130, 1226, 142), "X": (1202, 142, 1214, 154), "B": (1226, 142, 1238, 154), "A": (1214, 154, 1226, 166),
    "BACK": (1008, 122, 1020, 130), "START": (1160, 122, 1172, 130),
    "L3": (989, 130, 1003, 144), "R3": (1177, 130, 1191, 144),
    "PADDLE2": (945, 232, 965, 240), "PADDLE4": (970, 232, 990, 240), "PADDLE1": (1215, 232, 1235, 240), "PADDLE3": (1190, 232, 1210, 240),
    "TP_L": (950, 186, 994, 226), "TP_R": (1186, 186, 1230, 226),
}
PAD_BUTTONS = {  # Deck source -> SDL controller button
    "A": sdl2.SDL_CONTROLLER_BUTTON_A, "B": sdl2.SDL_CONTROLLER_BUTTON_B, "X": sdl2.SDL_CONTROLLER_BUTTON_X,
    "Y": sdl2.SDL_CONTROLLER_BUTTON_Y, "LB": sdl2.SDL_CONTROLLER_BUTTON_LEFTSHOULDER,
    "RB": sdl2.SDL_CONTROLLER_BUTTON_RIGHTSHOULDER, "L3": sdl2.SDL_CONTROLLER_BUTTON_LEFTSTICK,
    "R3": sdl2.SDL_CONTROLLER_BUTTON_RIGHTSTICK, "START": sdl2.SDL_CONTROLLER_BUTTON_START,
    "DPAD_UP": sdl2.SDL_CONTROLLER_BUTTON_DPAD_UP, "DPAD_DOWN": sdl2.SDL_CONTROLLER_BUTTON_DPAD_DOWN,
    "DPAD_LEFT": sdl2.SDL_CONTROLLER_BUTTON_DPAD_LEFT, "DPAD_RIGHT": sdl2.SDL_CONTROLLER_BUTTON_DPAD_RIGHT,
    "PADDLE1": sdl2.SDL_CONTROLLER_BUTTON_PADDLE1, "PADDLE2": sdl2.SDL_CONTROLLER_BUTTON_PADDLE2,
    "PADDLE3": sdl2.SDL_CONTROLLER_BUTTON_PADDLE3, "PADDLE4": sdl2.SDL_CONTROLLER_BUTTON_PADDLE4,
}


class PadSnapshot:
    """Raw Deck state for one frame: which sources are 'on', and stick vectors (-1..1)."""

    def __init__(self, pad=None, fake=None, read_axis=None):
        self.on, self.sticks, self.back = set(), {"LEFT_STICK": (0.0, 0.0), "RIGHT_STICK": (0.0, 0.0)}, False
        if fake is not None:
            self.on = set(fake.get("on", ())); self.sticks.update(fake.get("sticks", {})); self.back = fake.get("back", False)
            self.raw = {k: (int(round(x * 32767)), int(round(y * 32767))) for k, (x, y) in self.sticks.items()}
            return
        self.raw = {"LEFT_STICK": (0, 0), "RIGHT_STICK": (0, 0)}
        if not pad: return
        gb = lambda b: sdl2.SDL_GameControllerGetButton(pad, b) == 1
        # the app's reader fixes the Deck's wrapped full-down Y (see deck_y_unwrap in vitalink_app.py)
        ga = (lambda a: read_axis(pad, a)) if read_axis else (lambda a: sdl2.SDL_GameControllerGetAxis(pad, a))
        for name, b in PAD_BUTTONS.items():
            if gb(b): self.on.add(name)
        if ga(sdl2.SDL_CONTROLLER_AXIS_TRIGGERLEFT) > TRIGGER_THRESHOLD: self.on.add("LT")
        if ga(sdl2.SDL_CONTROLLER_AXIS_TRIGGERRIGHT) > TRIGGER_THRESHOLD: self.on.add("RT")
        self.back = gb(sdl2.SDL_CONTROLLER_BUTTON_BACK)
        for name, ax, ay in (("LEFT_STICK", sdl2.SDL_CONTROLLER_AXIS_LEFTX, sdl2.SDL_CONTROLLER_AXIS_LEFTY),
                             ("RIGHT_STICK", sdl2.SDL_CONTROLLER_AXIS_RIGHTX, sdl2.SDL_CONTROLLER_AXIS_RIGHTY)):
            rx, ry = ga(ax), ga(ay)
            self.raw[name] = (rx, ry)
            self.sticks[name] = (max(-1.0, rx / 32767.0), max(-1.0, ry / 32767.0))

    def stick_mag(self, name):
        x, y = self.sticks[name]; return math.hypot(x, y)


# ------------------------------------------------------------------ the screen
class Mapper:
    def __init__(self, ren, editor, ctx):
        """ctx: dict with get_pad(), stick_value(x16, y16), save(profile)->path, close(), video_tex() -> tex|None,
        fallback_draw (bitmap text), quit(). Options (touchscreen front|rear) live in the profile."""
        self.ren, self.ed, self.ctx = ren, editor, ctx
        self.text = Text(ren, ctx["fallback_draw"])
        self.view = "front"
        self.focus = "cross"
        self.capture = None          # {"target": id, "until": t, "armed": bool}
        self.toast, self.toast_until = "", 0.0
        self.confirm_discard_until = 0.0
        self.prev_on, self.prev_back = set(), False
        self.nav_repeat_t, self.nav_dir = 0.0, None
        self.exit_hold_t = None
        self.fake_pad = None         # tests / --render-mapper
        self.now = time.monotonic()

    # ---------------------------------------------------------- helpers
    @property
    def profile(self): return self.ed.profile

    def items(self, view=None):
        return FRONT_ITEMS if (view or self.view) == "front" else REAR_ITEMS

    def say(self, msg, secs=2.5):
        self.toast, self.toast_until = msg, self.now + secs

    def label(self, tid):
        if tid in OPTION_LABEL: return OPTION_LABEL[tid]
        v = vm.vita_input(tid); return v["label"] if v else tid

    def touchscreen(self):
        return self.profile.options.get("touchscreen", "front")

    def snapshot(self):
        return PadSnapshot(fake=self.fake_pad) if self.fake_pad is not None else PadSnapshot(self.ctx["get_pad"](), read_axis=self.ctx.get("read_axis"))

    def live_targets(self, snap):
        """Vita inputs the current Deck state would drive right now (live visualizer)."""
        out = set()
        for tid, srcs in self.profile.bindings.items():
            for s in srcs:
                if s in snap.on or (s in vm.DECK_STICKS and snap.stick_mag(s) > 0.15): out.add(tid)
        return out

    # ---------------------------------------------------------- actions
    def activate(self, tid):
        if tid == "opt_touch":
            new = "rear" if self.touchscreen() == "front" else "front"
            self.ed.set_option("touchscreen", new)
            self.say("Deck touchscreen now drives the Vita %s touch (Menu = save)" % new.upper()); return
        v = vm.vita_input(tid)
        if v is None: return
        if v["locked"]:
            self.say(v["locked"], 4); return
        self.capture = {"target": tid, "until": self.now + CAPTURE_S, "armed": False, "b_down": None}

    def finish_capture(self, src):
        tid = self.capture["target"]; self.capture = None
        try:
            r = self.ed.bind(tid, src)
        except vm.MappingError as e:
            self.say(str(e), 4); return
        msg = "%s now drives %s" % (vm.deck_label(src), self.label(tid))
        if r["moved_from"]: msg += "   (moved off %s)" % ", ".join(self.label(t) for t in r["moved_from"])
        self.say(msg, 3.5)

    def clear_focus(self):
        if self.focus in OPTION_LABEL: return
        v = vm.vita_input(self.focus)
        if v and v["locked"]: self.say(v["locked"], 4); return
        if self.ed.clear(self.focus): self.say("%s cleared (L1 = undo)" % self.label(self.focus))

    def save(self):
        try:
            path = self.ctx["save"](self.ed.profile)
        except Exception as e:
            self.say("Save failed: %s" % e, 5); return False
        self.ed.mark_saved(); self.say("Saved and applied: %s" % os.path.basename(path), 3)
        return True

    def close(self, force=False):
        if self.ed.dirty and not force and self.now > self.confirm_discard_until:
            self.confirm_discard_until = self.now + 3.0
            self.say("Unsaved changes. Press B again to discard, Menu to save.", 3); return
        self.ctx["close"]()

    def flip_view(self):
        self.view = "rear" if self.view == "front" else "front"
        if self.focus not in self.items(): self.focus = "rear_ul" if self.view == "rear" else "cross"

    def move_focus(self, dx, dy):
        items = self.items(); cx, cy = items[self.focus]["c"]
        best, bd = None, 1e9
        for k, it in items.items():
            if k == self.focus: continue
            x, y = it["c"]; ddx, ddy = x - cx, y - cy
            along = ddx * dx + ddy * dy
            if along <= 4: continue
            across = abs(ddx * dy) + abs(ddy * dx)
            d = along + across * 2.2
            if d < bd: best, bd = k, d
        if best: self.focus = best

    def hit(self, x, y):
        for k, it in self.items().items():
            if isinstance(it["shape"], tuple):
                _, x1, y1, x2, y2 = it["shape"]
                if x1 - 4 <= x <= x2 + 4 and y1 - 4 <= y <= y2 + 4: return k
            elif math.hypot(x - it["c"][0], y - it["c"][1]) <= max(it["r"], 14) + 4:
                return k
        # the other view's thumbnail
        if 30 <= x <= 300 and 590 <= y <= 780: return "__flip__"
        return None

    # ---------------------------------------------------------- input
    def handle_event(self, e):
        t = e.type
        if t == sdl2.SDL_KEYDOWN and not e.key.repeat:
            k, mod = e.key.keysym.sym, e.key.keysym.mod
            if self.capture:
                if k == sdl2.SDLK_ESCAPE: self.capture = None; self.say("Cancelled")
                else:
                    name = sdl2.SDL_GetKeyName(k).decode()
                    if name: self.finish_capture(vm.KEY_PREFIX + name)
                return
            ctrl = mod & sdl2.KMOD_CTRL
            if ctrl and k == sdl2.SDLK_z: self.ed.undo() and self.say("Undo")
            elif ctrl and k == sdl2.SDLK_y: self.ed.redo() and self.say("Redo")
            elif ctrl and k == sdl2.SDLK_s: self.save()
            elif k in (sdl2.SDLK_RETURN, sdl2.SDLK_SPACE): self.activate(self.focus)
            elif k in (sdl2.SDLK_DELETE, sdl2.SDLK_BACKSPACE): self.clear_focus()
            elif k == sdl2.SDLK_TAB: self.flip_view()
            elif k == sdl2.SDLK_ESCAPE or k == sdl2.SDLK_F5: self.close()
            elif k == sdl2.SDLK_UP: self.move_focus(0, -1)
            elif k == sdl2.SDLK_DOWN: self.move_focus(0, 1)
            elif k == sdl2.SDLK_LEFT: self.move_focus(-1, 0)
            elif k == sdl2.SDLK_RIGHT: self.move_focus(1, 0)
        elif t == sdl2.SDL_MOUSEBUTTONDOWN and e.button.button == sdl2.SDL_BUTTON_LEFT and not self.capture:
            self.click(e.button.x, e.button.y)
        elif t == sdl2.SDL_FINGERDOWN and not self.capture:
            self.click(int(e.tfinger.x * W), int(e.tfinger.y * H))

    def click(self, x, y):
        """Tap/click = select and inspect. Binding starts only from A / Enter or the panel's Bind button."""
        bx1, by1, bx2, by2 = BIND_BUTTON
        if bx1 <= x <= bx2 and by1 <= y <= by2: self.activate(self.focus); return
        k = self.hit(x, y)
        if k == "__flip__": self.flip_view()
        elif k: self.focus = k

    def tick(self, now):
        """Poll the pad (edges), run capture, navigation and the escape combo."""
        self.now = now
        snap = self.snapshot()
        edge = lambda n: n in snap.on and n not in self.prev_on
        # escape: hold View + Menu 1.5 s quits the whole app, always
        if snap.back and "START" in snap.on:
            self.exit_hold_t = self.exit_hold_t or now
            if now - self.exit_hold_t > 1.5: self.ctx["quit"]()
        else:
            self.exit_hold_t = None
        if self.capture:
            c = self.capture
            b_held = "B" in snap.on
            if b_held and c.get("b_down") is None and "B" not in self.prev_on: c["b_down"] = now
            want_stick = vm.vita_input(c["target"])["kind"] == "stick"
            if snap.back and not self.prev_back:
                self.capture = None; self.say("Cancelled")
            elif c.get("b_down") is not None and not b_held:
                # B tapped (let go before the hold time): cancel
                self.capture = None; self.say("Cancelled")
            elif c.get("b_down") is not None and now - c["b_down"] >= B_HOLD_BIND:
                if want_stick or not c["armed"]: self.capture = None; self.say("Cancelled")
                else: self.finish_capture("B")
            elif now > c["until"]:
                self.capture = None; self.say("Nothing pressed. Cancelled.")
            elif not c["armed"]:
                if not snap.on and all(snap.stick_mag(s) < 0.3 for s in vm.DECK_STICKS): c["armed"] = True
            elif c.get("b_down") is None:
                if want_stick:
                    for s in vm.DECK_STICKS:
                        if snap.stick_mag(s) > STICK_CAPTURE: self.finish_capture(s); break
                else:
                    for s in vm.DECK_BUTTONS:
                        if s != "B" and edge(s): self.finish_capture(s); break
        elif not snap.back:
            if edge("A"): self.activate(self.focus)
            elif edge("B"): self.close()
            elif edge("X"): self.clear_focus()
            elif edge("Y"): self.flip_view()
            elif edge("LB"): self.ed.undo() and self.say("Undo")
            elif edge("RB"): self.ed.redo() and self.say("Redo")
            elif edge("START"): self.save()
            # v0.5.1: only the D-pad moves the selection. The sticks never do, so a selected stick can be
            # pushed all the way round to see its deadzone and range (inspect mode).
            d = None
            for n, v in (("DPAD_UP", (0, -1)), ("DPAD_DOWN", (0, 1)), ("DPAD_LEFT", (-1, 0)), ("DPAD_RIGHT", (1, 0))):
                if n in snap.on: d = v
            if d is None: self.nav_dir = None
            elif d != self.nav_dir or now >= self.nav_repeat_t:
                self.move_focus(*d)
                self.nav_repeat_t = now + (0.35 if d != self.nav_dir else 0.14); self.nav_dir = d
        self.prev_on, self.prev_back = set(snap.on), snap.back
        return snap

    # ---------------------------------------------------------- drawing
    def _rgba(self, c, a=255): return (c[0], c[1], c[2], a)

    def box(self, x1, y1, x2, y2, rad, c, a=255, fill=True):
        f = gfx.roundedBoxRGBA if fill else gfx.roundedRectangleRGBA
        f(self.ren, int(x1), int(y1), int(x2), int(y2), int(rad), *self._rgba(c, a))

    def circle(self, x, y, r, c, a=255, fill=True):
        if fill: gfx.filledCircleRGBA(self.ren, int(x), int(y), int(r), *self._rgba(c, a))
        gfx.aacircleRGBA(self.ren, int(x), int(y), int(r), *self._rgba(c, a))

    def ring(self, x, y, r, c, width=3, a=255):
        for i in range(width): gfx.aacircleRGBA(self.ren, int(x), int(y), int(r + i), *self._rgba(c, a))

    def frame(self, x1, y1, x2, y2, rad, c, width=3, a=255):
        for i in range(width): gfx.roundedRectangleRGBA(self.ren, int(x1 - i), int(y1 - i), int(x2 + i), int(y2 + i), int(rad + i), *self._rgba(c, a))

    def symbol(self, tid, x, y, r, live):
        """The Vita's own markings, so the picture reads as a Vita, not as Deck labels."""
        c = (20, 40, 25) if live else PS_COL.get(tid, (190, 196, 210))
        q = r * 0.5
        if tid == "triangle": gfx.aatrigonRGBA(self.ren, int(x), int(y - q), int(x - q), int(y + q * 0.8), int(x + q), int(y + q * 0.8), *c, 255)
        elif tid == "circle": self.ring(x, y, q, c, 2)
        elif tid == "cross":
            gfx.thickLineRGBA(self.ren, int(x - q), int(y - q), int(x + q), int(y + q), 2, *c, 255)
            gfx.thickLineRGBA(self.ren, int(x - q), int(y + q), int(x + q), int(y - q), 2, *c, 255)
        elif tid == "square": gfx.rectangleRGBA(self.ren, int(x - q), int(y - q), int(x + q), int(y + q), *c, 255)
        elif tid in ("up", "down", "left", "right"):
            dx, dy = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}[tid]
            px, py = -dy, dx
            gfx.filledTrigonRGBA(self.ren, int(x + dx * q), int(y + dy * q), int(x - dx * q * 0.4 + px * q * 0.7), int(y - dy * q * 0.4 + py * q * 0.7),
                                 int(x - dx * q * 0.4 - px * q * 0.7), int(y - dy * q * 0.4 - py * q * 0.7), *c, 255)

    def tag(self, x, y, text, kind="bound", size=14):
        """A Deck-control chip: which Deck control drives this Vita input."""
        w, h = self.text.size(text, size)
        bg = {"bound": COL["tag"], "unmapped": (70, 45, 10), "live": (30, 90, 50), "fixed": (50, 52, 60)}[kind]
        fg = {"bound": COL["text"], "unmapped": COL["unmapped"], "live": COL["live"], "fixed": COL["dim"]}[kind]
        self.box(x - w / 2 - 8, y - 2, x + w / 2 + 8, y + h + 1, (h + 3) // 2, bg, 235)
        self.text.draw(x, y, text, size, fg, "center")

    def item_state(self, tid, live):
        if tid in OPTION_LABEL: return "option"
        v = vm.vita_input(tid)
        if v["locked"]: return "locked"
        if tid in live: return "live"
        if self.profile.bindings.get(tid): return "bound"
        return "unmapped" if v["required"] else "free"

    def draw_item(self, tid, it, live, snap, ox=0, oy=0, s=1.0, small=False):
        T = lambda x, y: (ox + x * s, oy + y * s)
        st = self.item_state(tid, live)
        pulse = 0.5 + 0.5 * math.sin(self.now * 5)
        fillc = {"live": COL["live"], "locked": COL["locked"]}.get(st, COL["ctrl"])
        edgec = {"unmapped": COL["unmapped"], "bound": COL["ctrl_edge"], "live": COL["live"], "locked": COL["locked"],
                 "free": COL["ctrl_edge"], "option": COL["focus"]}[st]
        shape = it["shape"]
        if isinstance(shape, tuple):
            _, x1, y1, x2, y2 = shape; (a, b), (c, d) = T(x1, y1), T(x2, y2)
            if tid.startswith("rear_"):
                self.box(a, b, c, d, 10 * s, COL["live"] if st == "live" else (52, 58, 72), 255)
            elif tid == "motion":
                self.box(a, b, c, d, 10 * s, (40, 42, 50), 255)
            elif tid == "opt_touch":
                self.box(a, b, c, d, 14 * s, (30, 60, 90), 255)
            else:
                self.box(a, b, c, d, 6 * s, fillc, 255)
            if st == "unmapped": self.frame(a, b, c, d, 8 * s, COL["unmapped"], 2 if small else 3, int(140 + 115 * pulse))
            else: self.frame(a, b, c, d, 8 * s, edgec, 1, 200)
            if tid == self.focus and not small: self.frame(a - 4, b - 4, c + 4, d + 4, 10, COL["focus"], 3)
        else:
            (x, y), r = T(*it["c"]), it["r"] * s
            if it["shape"] == "zone":
                if st == "live": self.circle(x, y, r, COL["live"], 200)
                else: self.ring(x, y, r, COL["bound"] if st == "bound" else COL["dim"], 2, 160 if st == "bound" else 70)
            elif it["shape"] == "square":
                self.box(x - r, y - r, x + r, y + r, 5 * s, fillc)
                self.symbol(tid, x, y, r, st == "live")
                if st == "unmapped": self.frame(x - r, y - r, x + r, y + r, 5 * s, COL["unmapped"], 2 if small else 3, int(140 + 115 * pulse))
            elif it["shape"] == "stick":
                self.circle(x, y, r, (30, 33, 40)); self.ring(x, y, r, edgec if st != "unmapped" else COL["unmapped"], 2 if small else 3,
                                                               255 if st != "unmapped" else int(140 + 115 * pulse))
                # live dot: where the Vita stick is being pushed by its Deck source
                srcs = [q for q in self.profile.bindings.get(tid, ()) if q in vm.DECK_STICKS]
                sx, sy = snap.sticks[srcs[0]] if srcs else (0.0, 0.0)
                self.circle(x + sx * r * 0.7, y + sy * r * 0.7, r * 0.45, COL["live"] if srcs and math.hypot(sx, sy) > 0.15 else COL["ctrl"])
            else:
                self.circle(x, y, r, fillc)
                self.symbol(tid, x, y, r, st == "live")
                if st == "unmapped": self.ring(x, y, r + 1, COL["unmapped"], 2 if small else 3, int(140 + 115 * pulse))
            if tid == self.focus and not small: self.ring(x, y, r + 6, COL["focus"], 3)
        return st

    def draw_vita(self, view, live, snap, ox=0, oy=0, s=1.0, small=False):
        T = lambda x, y: (ox + x * s, oy + y * s)
        (a, b), (c, d) = T(BODY[0], BODY[1]), T(BODY[2], BODY[3])
        self.box(a, b, c, d, 150 * s, COL["body"]); self.frame(a, b, c, d, 150 * s, COL["body_edge"], 2 if not small else 1)
        items = self.items(view)
        if view == "front":
            (a, b), (c, d) = T(SCREEN[0], SCREEN[1]), T(SCREEN[2], SCREEN[3])
            self.box(a, b, c, d, 4, COL["screen"])
            tex = self.ctx["video_tex"]() if not small else None
            if tex: sdl2.SDL_SetTextureAlphaMod(tex, 110); sdl2.SDL_RenderCopy(self.ren, tex, None, sdl2.SDL_Rect(int(a), int(b), int(c - a), int(d - b))); sdl2.SDL_SetTextureAlphaMod(tex, 255)
            for k in (2, 4):  # tap grid lines
                x = a + (c - a) * k / 6; y = b + (d - b) * k / 6
                gfx.lineRGBA(self.ren, int(x), int(b + 4), int(x), int(d - 4), 70, 80, 100, 120)
                gfx.lineRGBA(self.ren, int(a + 4), int(y), int(c - 4), int(y), 70, 80, 100, 120)
        else:
            (a, b), (c, d) = T(REARPAD[0], REARPAD[1]), T(REARPAD[2], REARPAD[3])
            self.box(a, b, c, d, 14 * s, (34, 38, 48)); self.frame(a, b, c, d, 14 * s, COL["body_edge"], 1)
        for tid, it in items.items():
            self.draw_item(tid, it, live, snap, ox, oy, s, small)
        if small: return
        # labels: Vita markings + a chip with the Deck control that drives each input
        for tid, it in items.items():
            x, y = it["c"]
            st = self.item_state(tid, live)
            srcs = self.profile.bindings.get(tid, ())
            tag = " + ".join(short(q) for q in srcs)
            kind = "live" if st == "live" else "bound" if tag else "unmapped"
            if tid == "opt_touch":
                ts = self.touchscreen()
                on_this = (ts == "front") == (view == "front")
                self.text.draw(x, y - 10, ("Deck touchscreen drives this side" if on_this else "Deck touchscreen drives the %s (tap to switch)" % ts),
                               14, COL["text"] if on_this else COL["dim"], "center")
            elif tid == "motion":
                self.text.draw(x, y - 18, "MOTION", 14, COL["dim"], "center"); self.text.draw(x, y + 1, "not yet", 13, COL["dim"], "center")
            elif tid.startswith("rear_"):
                self.text.draw(x, y - 24, self.label(tid).replace("Rear touch ", "").upper(), 14, COL["dim"], "center")
                self.tag(x, y + 2, tag or "UNMAPPED", kind, 18)
            elif tid.startswith("front_"):
                if tag: self.tag(x, y - 9, tag, kind, 13)
            elif tid in ("l1", "r1"):
                self.text.draw(x, y - 9, "L" if tid == "l1" else "R", 14, COL["text"], "center")
                self.tag(x, y - 34, tag or "!", kind)
            elif tid in ("select", "start"):
                self.text.draw(x, y - 30, tid.upper(), 11, COL["dim"], "center")
                if tid == "select": self.tag(x - 8, y + 14, "View tap", "fixed", 12)
                else: self.tag(x + 12, y + 14, tag or "!", kind, 12)
            elif tid == "ps":
                self.text.draw(x, y - 9, "PS", 12, COL["text"], "center")
                self.tag(x, y + 20, tag or "View+X", kind if tag else "fixed", 12)
            else:
                dx, dy = TAG_AT.get(tid, (0, 22))
                self.tag(x + dx, y + dy, tag or "!", kind)

    def draw_deck(self, snap):
        x1, y1, x2, y2 = DECK
        self.box(x1, y1 + 14, x2, y2, 40, COL["body"]); self.frame(x1, y1 + 14, x2, y2, 40, COL["body_edge"], 1)
        self.box(1030, 120, 1150, 196, 4, COL["screen"]); self.text.draw(1090, 150, "Steam Deck", 12, COL["dim"], "center")
        hl = set(self.profile.bindings.get(self.focus, ())) if self.focus not in OPTION_LABEL else set()
        if self.focus == "opt_touch": hl = {"SCREEN"}
        for name, (a, b, c, d) in DECK_ITEMS.items():
            on = name in snap.on or (name in vm.DECK_STICKS and snap.stick_mag(name) > 0.15) or (name == "BACK" and snap.back)
            col = COL["live"] if on else COL["focus"] if name in hl else COL["ctrl"]
            if name in ("LEFT_STICK", "RIGHT_STICK"): self.circle((a + c) / 2, (b + d) / 2, (c - a) / 2, col)
            elif name in ("L3", "R3"):
                if name in hl or on: self.ring((a + c) / 2, (b + d) / 2, (c - a) / 2 + 6, col, 2)
            else: self.box(a, b, c, d, 3, col)
        if "SCREEN" in hl: self.frame(1030, 120, 1150, 196, 4, COL["focus"], 2)
        self.text.draw(1090, 258, "Deck control for the selected Vita input lights blue. Pressed = green.", 12, COL["dim"], "center")

    def draw_panel(self, snap, live):
        x, y = 930, 290
        self.box(x - 10, y - 10, 1260, 640, 12, COL["panel"])
        v = vm.vita_input(self.focus) if self.focus not in OPTION_LABEL else None
        self.text.draw(x, y, self.label(self.focus), 26)
        y += 40
        if self.focus == "opt_touch":
            ts = self.touchscreen()
            self.text.draw(x, y, "Touching the Deck screen sends:", 16, COL["dim"]); y += 24
            self.text.draw(x, y, "Vita %s touch" % ts.upper(), 22, COL["ok"]); y += 34
            self.text.draw(x, y, "A = switch.  In game: View + D-pad Left.", 15, COL["dim"]); y += 30
        elif v and v["locked"]:
            self.text.draw(x, y, "Fixed", 18, COL["locked"]); y += 28
            for line in _wrap(v["locked"], 40): self.text.draw(x, y, line, 15, COL["dim"]); y += 22
        else:
            srcs = self.profile.bindings.get(self.focus, ())
            self.text.draw(x, y, "Driven by", 16, COL["dim"]); y += 24
            self.text.draw(x, y, " + ".join(vm.deck_label(q) for q in srcs) or "nothing yet", 24,
                           COL["text"] if srcs else COL["unmapped"]); y += 38
            if v and v["kind"] == "stick":
                src = next((q for q in srcs if q in vm.DECK_STICKS), None)
                if src:
                    y = self.draw_stick_inspect(x, y, snap, src)
            for q in srcs:
                others = [t for t in self.profile.targets_for(q) if t != self.focus]
                if others: self.text.draw(x, y, "%s also drives %s" % (vm.deck_label(q), ", ".join(self.label(t) for t in others)), 14, COL["warn"]); y += 22
                if q in vm.SELECT_COMBO_SHADOWED: self.text.draw(x, y, "Note: View + %s is a Vita Link hotkey" % vm.deck_label(q), 13, COL["dim"]); y += 20
        self.draw_bind_button()
        if v and v["kind"] == "stick" and not v["locked"]: return   # the inspector uses the space
        y = max(y + 10, 500)
        un = self.profile.unmapped()
        if un:
            self.text.draw(x, y, "%d Vita input%s with no Deck control:" % (len(un), "" if len(un) == 1 else "s"), 15, COL["warn"]); y += 22
            for line in _wrap(", ".join(self.label(t) for t in un), 44)[:3]: self.text.draw(x, y, line, 14, COL["unmapped"]); y += 20
        else:
            self.text.draw(x, y, "Every Vita input has a Deck control.", 15, COL["ok"]); y += 22

    def stick_readout(self, snap, src):
        """(raw x16, raw y16, sent (x, y) or None) for a Deck stick, through the app's real conversion."""
        rx, ry = snap.raw.get(src, (0, 0))
        return rx, ry, self.ctx["stick_value"](rx, ry)

    def draw_stick_inspect(self, x, y, snap, src):
        """Inspect mode: where the Deck stick is, the deadzone and full-push rings, and what the Vita gets."""
        dz, anti, outer = self.ctx.get("stick_params", lambda: (0.15, 0.0, 1.0))()
        rx, ry, val = self.stick_readout(snap, src)
        R = 66; cx, cy = x + R + 4, y + R + 4
        self.circle(cx, cy, R, (22, 25, 32)); self.ring(cx, cy, R, COL["ctrl_edge"], 2)
        self.ring(cx, cy, max(2, int(R * outer)), COL["ok"], 2, 200)          # full push from here
        self.circle(cx, cy, max(2, int(R * dz)), (70, 50, 30), 230)           # deadzone (nothing sent)
        self.ring(cx, cy, max(2, int(R * dz)), COL["warn"], 2)
        sx, sy = snap.sticks[src]
        self.circle(cx + sx * R, cy + sy * R, 7, COL["text"])                # Deck stick, raw
        if val:
            ox, oy = (val[0] - 128) / 127.5, (val[1] - 128) / 127.5
            self.circle(cx + ox * R, cy + oy * R, 6, COL["live"])             # what the Vita gets
        tx = x + 2 * R + 20; ty = y
        self.text.draw(tx, ty, "Deck raw", 13, COL["dim"]); ty += 18
        self.text.draw(tx, ty, "X %d" % rx, 15); ty += 20
        self.text.draw(tx, ty, "Y %d" % ry, 15); ty += 26
        self.text.draw(tx, ty, "Sent to Vita", 13, COL["dim"]); ty += 18
        self.text.draw(tx, ty, ("X %d" % val[0]) if val else "centre", 15, COL["ok"]); ty += 20
        self.text.draw(tx, ty, ("Y %d" % val[1]) if val else "(deadzone)", 15, COL["ok"]); ty += 24
        y += 2 * R + 14
        cap = self.ctx.get("stick_cap", lambda: None)()
        self.text.draw(x, y, "deadzone %.2f   full push at %.0f%%%s%s" % (dz, outer * 100, ("   anti-deadzone %.2f" % anti) if anti else "",
                                                                     ("   range cap %d-%d" % cap) if cap else ""), 13, COL["dim"]); y += 18
        self.text.draw(x, y, "0 = up/left, 128 = centre, 255 = down/right", 12, COL["dim"]); y += 18
        return y

    def draw_bind_button(self):
        x1, y1, x2, y2 = BIND_BUTTON
        v = vm.vita_input(self.focus) if self.focus not in OPTION_LABEL else None
        if self.focus in OPTION_LABEL: label = "A  Switch"
        elif v and v["locked"]: return
        else: label = "A  Bind a Deck control..."
        self.box(x1, y1, x2, y2, 12, (36, 70, 110)); self.frame(x1, y1, x2, y2, 12, COL["focus"], 2)
        self.text.draw((x1 + x2) // 2, y1 + 9, label, 17, COL["text"], "center")

    def render(self, now=None):
        self.now = now or time.monotonic()
        snap = self.snapshot()
        live = self.live_targets(snap)
        ren = self.ren
        sdl2.SDL_RenderSetLogicalSize(ren, W, H)
        sdl2.SDL_SetRenderDrawBlendMode(ren, sdl2.SDL_BLENDMODE_BLEND)
        sdl2.SDL_SetRenderDrawColor(ren, *COL["bg"], 255); sdl2.SDL_RenderClear(ren)
        # header
        self.text.draw(30, 22, "Vita Link  ·  Controls", 26)
        self.text.draw(330, 30, "profile: %s%s" % (self.profile.name, "   (unsaved)" if self.ed.dirty else ""), 16,
                       COL["warn"] if self.ed.dirty else COL["dim"])
        for i, v in enumerate(("front", "rear")):
            x = 640 + i * 130; sel = v == self.view
            self.box(x, 20, x + 120, 54, 16, (40, 90, 140) if sel else COL["panel"])
            self.text.draw(x + 60, 27, "%s VIEW" % v.upper(), 15, COL["text"] if sel else COL["dim"], "center")
        self.text.draw(1250, 30, "Y = flip", 14, COL["dim"], "right")
        self.draw_vita(self.view, live, snap)
        # the other side, small; tap it to flip
        other = "rear" if self.view == "front" else "front"
        self.box(30, 590, 300, 780, 12, COL["panel"])
        self.draw_vita(other, live, snap, ox=30 - 60 * 0.3 + 12, oy=590 - 130 * 0.3 + 24, s=0.3, small=True)
        self.text.draw(165, 752, "%s view (tap or Y)" % other.upper(), 13, COL["dim"], "center")
        oth_un = [t for t in self.profile.unmapped() if t in self.items(other) and t not in self.items()]
        if oth_un: self.text.draw(165, 568, "%d unmapped on this side" % len(oth_un), 13, COL["unmapped"], "center")
        self.draw_deck(snap)
        self.draw_panel(snap, live)
        # issues + legend
        iss = self.profile.issues()
        y = 600
        for line in iss[:3]:
            self.text.draw(330, y, "! " + line, 14, COL["warn"]); y += 22
        self.text.draw(330, 740, "Tap/D-pad  select      A  bind      X  clear      Y  front/rear      L1/R1  undo/redo      Menu  save      B  back",
                       16, COL["text"])
        self.text.draw(330, 766, "Hold View + Menu 1.5 s: quit Vita Link (always works).  Mouse/touch: tap a Vita input.  Keyboard: arrows, Enter, Del, Tab, Ctrl+Z/Y/S, Esc.",
                       12, COL["dim"])
        if self.capture: self.draw_capture()
        if self.now < self.toast_until:
            w, _ = self.text.size(self.toast, 18)
            self.box(640 - w // 2 - 18, 682, 640 + w // 2 + 18, 718, 14, (20, 60, 40), 235)
            self.text.draw(640, 688, self.toast, 18, COL["ok"], "center")
        sdl2.SDL_RenderSetLogicalSize(ren, 0, 0)

    def draw_capture(self):
        c = self.capture
        sdl2.SDL_SetRenderDrawBlendMode(self.ren, sdl2.SDL_BLENDMODE_BLEND)
        sdl2.SDL_SetRenderDrawColor(self.ren, 0, 0, 0, 150); sdl2.SDL_RenderFillRect(self.ren, sdl2.SDL_Rect(0, 0, W, H))
        self.box(340, 250, 940, 450, 18, COL["panel"], 250); self.frame(340, 250, 940, 450, 18, COL["focus"], 2)
        v = vm.vita_input(c["target"])
        self.text.draw(640, 275, "Press the Deck control for", 20, COL["dim"], "center")
        self.text.draw(640, 308, v["label"], 34, COL["text"], "center")
        what = "Push a Deck stick" if v["kind"] == "stick" else "Any button, trigger, back grip, or a keyboard key"
        if not c["armed"]: what = "Let go of everything first…"
        if c.get("b_down") is not None and v["kind"] != "stick": what = "Keep holding B to bind B (let go = cancel)"
        self.text.draw(640, 362, what, 16, COL["dim"], "center")
        left = max(0.0, c["until"] - self.now) / CAPTURE_S
        self.box(390, 400, 390 + int(500 * left), 410, 5, COL["focus"])
        self.text.draw(640, 420, "B (tap), View or Esc = cancel" + ("" if v["kind"] == "stick" else "   ·   hold B 1 s = bind B"), 14, COL["dim"], "center")


def _wrap(s, n):
    out, line = [], ""
    for w in s.split():
        if len(line) + len(w) + 1 > n and line: out.append(line); line = w
        else: line = (line + " " + w).strip()
    if line: out.append(line)
    return out
