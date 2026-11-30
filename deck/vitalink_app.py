#!/usr/bin/env python3
# Vita Link v0.1 - see the PS Vita screen (udcd_uvc USB video) and control the Vita
# (vitacompanion over Wi-Fi) from a Steam Deck or a Linux PC.
#
# MIT License. Copyright (c) 2026 MrBlue1o7.
# Permission is hereby granted, free of charge, to any person obtaining a copy of this software
# and associated documentation files (the "Software"), to deal in the Software without restriction,
# including without limitation the rights to use, copy, modify, merge, publish, distribute,
# sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions: The above copyright notice and this
# permission notice shall be included in all copies or substantial portions of the Software.
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.
#
# Uses PySDL2 (public domain / zlib) and SDL2 (zlib) from the bundled pysdl2-dll wheel.
# Video is read straight from V4L2 with ctypes (no OBS code, no OpenCV).
import argparse, ctypes, errno, fcntl, glob, mmap, os, socket, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor"))
if os.environ.get("VITALINK_SYSTEM_SDL") == "1":
    os.environ["PYSDL2_DLL_PATH"] = "system"
import warnings; warnings.filterwarnings("ignore", message="Using SDL2 binaries")
import sdl2

VERSION = "0.1"
VITA_W, VITA_H = 960, 544
TOUCH_W, TOUCH_H = 1920, 1088

# ----------------------------------------------------------------------------- V4L2 capture
c_u32, c_u8 = ctypes.c_uint32, ctypes.c_uint8
def _IOC(d, nr, size): return (d << 30) | (size << 16) | (ord("V") << 8) | nr
class v4l2_pix_format(ctypes.Structure):
    _fields_ = [(n, c_u32) for n in "width height pixelformat field bytesperline sizeimage colorspace priv flags ycbcr_enc quantization xfer_func".split()]
class _fmt_u(ctypes.Union):
    _fields_ = [("pix", v4l2_pix_format), ("raw", c_u8 * 200), ("_a", ctypes.c_uint64)]
class v4l2_format(ctypes.Structure):
    _fields_ = [("type", c_u32), ("fmt", _fmt_u)]
class v4l2_requestbuffers(ctypes.Structure):
    _fields_ = [("count", c_u32), ("type", c_u32), ("memory", c_u32), ("capabilities", c_u32), ("flags", c_u8), ("reserved", c_u8 * 3)]
class _timeval(ctypes.Structure):
    _fields_ = [("sec", ctypes.c_long), ("usec", ctypes.c_long)]
class _timecode(ctypes.Structure):
    _fields_ = [("type", c_u32), ("flags", c_u32), ("frames", c_u8), ("seconds", c_u8), ("minutes", c_u8), ("hours", c_u8), ("userbits", c_u8 * 4)]
class _m_u(ctypes.Union):
    _fields_ = [("offset", c_u32), ("userptr", ctypes.c_ulong), ("planes", ctypes.c_void_p), ("fd", ctypes.c_int32)]
class v4l2_buffer(ctypes.Structure):
    _fields_ = [("index", c_u32), ("type", c_u32), ("bytesused", c_u32), ("flags", c_u32), ("field", c_u32),
                ("timestamp", _timeval), ("timecode", _timecode), ("sequence", c_u32), ("memory", c_u32),
                ("m", _m_u), ("length", c_u32), ("reserved2", c_u32), ("request_fd", ctypes.c_int32)]
class v4l2_captureparm(ctypes.Structure):
    _fields_ = [("capability", c_u32), ("capturemode", c_u32), ("tpf_num", c_u32), ("tpf_den", c_u32),
                ("extendedmode", c_u32), ("readbuffers", c_u32), ("reserved", c_u32 * 4)]
class _parm_u(ctypes.Union):
    _fields_ = [("capture", v4l2_captureparm), ("raw", c_u8 * 200)]
class v4l2_streamparm(ctypes.Structure):
    _fields_ = [("type", c_u32), ("parm", _parm_u)]
assert ctypes.sizeof(v4l2_format) == 208 and ctypes.sizeof(v4l2_buffer) == 88 and ctypes.sizeof(v4l2_streamparm) == 204
VIDIOC_S_FMT = _IOC(3, 5, 208); VIDIOC_REQBUFS = _IOC(3, 8, 20); VIDIOC_QUERYBUF = _IOC(3, 9, 88)
VIDIOC_QBUF = _IOC(3, 15, 88); VIDIOC_DQBUF = _IOC(3, 17, 88); VIDIOC_STREAMON = _IOC(1, 18, 4)
VIDIOC_STREAMOFF = _IOC(1, 19, 4); VIDIOC_S_PARM = _IOC(3, 22, 204)
FOURCC_NV12 = ord("N") | ord("V") << 8 | ord("1") << 16 | ord("2") << 24
CAP = 1  # V4L2_BUF_TYPE_VIDEO_CAPTURE
MEM_MMAP = 1

def find_vita_device():
    for d in sorted(glob.glob("/sys/class/video4linux/video*")):
        try:
            name = open(d + "/name").read().strip().lower()
            idx = open(d + "/index").read().strip() if os.path.exists(d + "/index") else "0"
        except OSError:
            continue
        if "psvita" in name and idx == "0":
            return "/dev/" + os.path.basename(d)
    return None

class VitaCapture:
    def __init__(self, dev, w=VITA_W, h=VITA_H, fps=60, nbuf=4):
        self.fd = os.open(dev, os.O_RDWR | os.O_NONBLOCK)
        self.bufs = []
        f = v4l2_format(); f.type = CAP
        p = f.fmt.pix; p.width, p.height, p.pixelformat, p.field = w, h, FOURCC_NV12, 1
        fcntl.ioctl(self.fd, VIDIOC_S_FMT, f)
        if p.pixelformat != FOURCC_NV12 or p.width != w or p.height != h:
            raise RuntimeError("Vita did not accept NV12 %dx%d (got %dx%d)" % (w, h, p.width, p.height))
        self.w, self.h, self.pitch = p.width, p.height, p.bytesperline or p.width
        try:
            sp = v4l2_streamparm(); sp.type = CAP; sp.parm.capture.tpf_num = 1; sp.parm.capture.tpf_den = fps
            fcntl.ioctl(self.fd, VIDIOC_S_PARM, sp)
        except OSError:
            pass
        rb = v4l2_requestbuffers(); rb.count, rb.type, rb.memory = nbuf, CAP, MEM_MMAP
        fcntl.ioctl(self.fd, VIDIOC_REQBUFS, rb)
        for i in range(rb.count):
            b = v4l2_buffer(); b.index, b.type, b.memory = i, CAP, MEM_MMAP
            fcntl.ioctl(self.fd, VIDIOC_QUERYBUF, b)
            mm = mmap.mmap(self.fd, b.length, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=b.m.offset)
            arr = (ctypes.c_char * b.length).from_buffer(mm)
            self.bufs.append([mm, arr])
            fcntl.ioctl(self.fd, VIDIOC_QBUF, b)
        fcntl.ioctl(self.fd, VIDIOC_STREAMON, ctypes.c_int(CAP))

    def latest(self):
        """Newest finished frame as (index, capture_time_monotonic) or None. Older ones are recycled."""
        got = None
        while True:
            b = v4l2_buffer(); b.type, b.memory = CAP, MEM_MMAP
            try:
                fcntl.ioctl(self.fd, VIDIOC_DQBUF, b)
            except OSError as e:
                if e.errno == errno.EAGAIN:
                    break
                raise
            if got is not None:
                self.requeue(got[0])
            got = (b.index, b.timestamp.sec + b.timestamp.usec / 1e6)
        return got

    def requeue(self, i):
        b = v4l2_buffer(); b.index, b.type, b.memory = i, CAP, MEM_MMAP
        fcntl.ioctl(self.fd, VIDIOC_QBUF, b)

    def ptr(self, i):
        return ctypes.addressof(self.bufs[i][1])

    def close(self):
        try:
            fcntl.ioctl(self.fd, VIDIOC_STREAMOFF, ctypes.c_int(CAP))
        except OSError:
            pass
        for b in self.bufs:
            b[1] = None
        for b in self.bufs:
            try: b[0].close()
            except Exception: pass
        os.close(self.fd)

# ----------------------------------------------------------------------------- vitacompanion link
class VitaLink(threading.Thread):
    """Sends only state changes to vitacompanion (port 1338).

    vitacompanion serves ONE command line per TCP connection and polls accept() every 100 ms,
    so we keep one connection pre-opened and waiting; a send then costs only ~3 ms on a LAN.
    Several changes go out together as one ';'-joined line."""
    STICK_INTERVAL = 1 / 60.0

    def __init__(self, host, port=1338, dry_run=False):
        super().__init__(daemon=True)
        self.host, self.port, self.dry = host, port, dry_run
        self.cv = threading.Condition()
        self.desired, self.sent = {}, None  # None = unknown -> resync with "release all"
        self.sock, self.sock_t = None, 0.0
        self.running = True
        self.status, self.rtt, self.last_line, self.last_err = "connecting", None, "", ""
        self.sent_count = 0
        self.last_stick_send = 0.0
        self.log = []

    def update(self, desired):
        with self.cv:
            if desired != self.desired:
                self.desired = dict(desired); self.cv.notify()

    def _diff(self, now):
        want, have = self.desired, (self.sent or {})
        cmds = [] if self.sent is not None else ["release all"]
        stick_ok = now - self.last_stick_send >= self.STICK_INTERVAL
        new = dict(have)
        for k in sorted(set(want) | set(have)):
            w, h = want.get(k), have.get(k)
            if w == h:
                continue
            kind, name = k.split(":", 1)
            if kind == "stick" and w is not None and h is not None and not stick_ok:
                continue
            if kind == "btn":
                cmds.append(("press " if w else "release ") + name)
            elif kind == "stick":
                cmds.append("release %s" % name if w is None else "press %s %d %d" % (name, w[0], w[1]))
                self.last_stick_send = now
            else:  # touch: "front-touch 0" / "rear-touch 2"
                cmds.append("release %s" % name if w is None else "press %s %d %d" % (name, w[0], w[1]))
            if w is None or w is False:
                new.pop(k, None)
            else:
                new[k] = w
            if len(cmds) >= 24:
                break
        return cmds, new

    def _connect(self):
        s = socket.create_connection((self.host, self.port), timeout=1.0)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock, self.sock_t = s, time.monotonic()

    def _drop(self):
        if self.sock:
            try: self.sock.close()
            except OSError: pass
        self.sock = None

    def _send_line(self, line):
        t0 = time.perf_counter()
        self.sock.sendall(line.encode())
        reply = b""
        self.sock.settimeout(1.5)
        while True:
            d = self.sock.recv(4096)
            if not d:
                break
            reply += d
        self._drop()
        return (time.perf_counter() - t0) * 1000, reply.decode(errors="replace")

    def run(self):
        backoff = 0.0
        while self.running:
            with self.cv:
                self.cv.wait(timeout=0.005)
            now = time.monotonic()
            if self.dry:
                cmds, new = self._diff(now)
                if cmds:
                    line = "; ".join(cmds); self.log.append(line); print("[dry-run]", line, flush=True)
                    self.sent, self.last_line, self.status, self.sent_count = new, line, "dry-run", self.sent_count + 1
                continue
            if self.sock is None:
                if now < backoff:
                    continue
                try:
                    self._connect(); backoff = 0.0
                    if self.status != "ok":
                        self.status = "ok"
                except OSError as e:
                    self.status, self.last_err, self.sent = "offline", str(e), None
                    backoff = now + 1.0
                    continue
            elif now - self.sock_t > 10.0:  # vitacompanion drops idle clients after 15 s
                self._drop(); continue
            cmds, new = self._diff(now)
            if not cmds:
                continue
            line = "; ".join(cmds) + "\n"
            try:
                rtt, reply = self._send_line(line)
                self.rtt = rtt if self.rtt is None else self.rtt * 0.8 + rtt * 0.2
                self.sent, self.last_line, self.sent_count = new, line.strip(), self.sent_count + 1
                self.log.append((line.strip(), round(rtt, 1), reply.strip().replace("\n", " | ")))
                if "rror" in reply:
                    self.last_err = reply.strip()[:80]
            except OSError as e:
                self._drop(); self.status, self.last_err, self.sent = "reconnecting", str(e), None

    def stop(self):
        self.running = False
        if not self.dry:
            try:
                self._drop(); self._connect(); self._send_line("release all\n")
            except OSError:
                pass

# ----------------------------------------------------------------------------- tiny bitmap font
_G = {"A":"010101111101101","B":"110101110101110","C":"011100100100011","D":"110101101101110","E":"111100110100111",
"F":"111100110100100","G":"011100101101011","H":"101101111101101","I":"111010010010111","J":"001001001101010",
"K":"101101110101101","L":"100100100100111","M":"101111111101101","N":"110101101101101","O":"010101101101010",
"P":"110101110100100","Q":"010101101110011","R":"110101110101101","S":"011100010001110","T":"111010010010010",
"U":"101101101101111","V":"101101101101010","W":"101101111111101","X":"101101010101101","Y":"101101010010010",
"Z":"111001010100111","0":"111101101101111","1":"010110010010111","2":"110001010100111","3":"110001010001110",
"4":"101101111001001","5":"111100110001110","6":"011100111101111","7":"111001010010010","8":"111101111101111",
"9":"111101111001110"," ":"000000000000000",":":"000010000010000",".":"000000000000010","-":"000000111000000",
"+":"000010111010000","/":"001001010100100","%":"101001010100101","(":"010100100100010",")":"010001001001010",
"=":"000111000111000",">":"100010001010100","_":"000000000000111"}

def draw_text(ren, x, y, text, s=3, color=(255, 255, 255)):
    sdl2.SDL_SetRenderDrawColor(ren, color[0], color[1], color[2], 255)
    rects = []
    for ch in text.upper():
        g = _G.get(ch, _G[" "])
        for i, bit in enumerate(g):
            if bit == "1":
                rects.append(sdl2.SDL_Rect(x + (i % 3) * s, y + (i // 3) * s, s, s))
        x += 4 * s
    if rects:
        arr = (sdl2.SDL_Rect * len(rects))(*rects)
        sdl2.SDL_RenderFillRects(ren, arr, len(rects))

# ----------------------------------------------------------------------------- input mapping
PAD_BUTTONS = [  # SDL GameController button -> Vita button
    (sdl2.SDL_CONTROLLER_BUTTON_A, "cross"), (sdl2.SDL_CONTROLLER_BUTTON_B, "circle"),
    (sdl2.SDL_CONTROLLER_BUTTON_X, "square"), (sdl2.SDL_CONTROLLER_BUTTON_Y, "triangle"),
    (sdl2.SDL_CONTROLLER_BUTTON_LEFTSHOULDER, "l"), (sdl2.SDL_CONTROLLER_BUTTON_RIGHTSHOULDER, "r"),
    (sdl2.SDL_CONTROLLER_BUTTON_DPAD_UP, "up"), (sdl2.SDL_CONTROLLER_BUTTON_DPAD_DOWN, "down"),
    (sdl2.SDL_CONTROLLER_BUTTON_DPAD_LEFT, "left"), (sdl2.SDL_CONTROLLER_BUTTON_DPAD_RIGHT, "right"),
    (sdl2.SDL_CONTROLLER_BUTTON_START, "start"),
]
# PS TV convention: L2/R2 = rear touch upper-left/right, L3/R3 = rear touch lower-left/right
REAR_ZONES = {"L2": (0, 480, 272), "R2": (1, 1440, 272), "L3": (2, 480, 816), "R3": (2, 1440, 816)}
KEYMAP = {  # PC keyboard -> Vita button
    sdl2.SDLK_UP: "up", sdl2.SDLK_DOWN: "down", sdl2.SDLK_LEFT: "left", sdl2.SDLK_RIGHT: "right",
    sdl2.SDLK_z: "cross", sdl2.SDLK_x: "circle", sdl2.SDLK_c: "square", sdl2.SDLK_v: "triangle",
    sdl2.SDLK_q: "l", sdl2.SDLK_e: "r", sdl2.SDLK_RETURN: "start", sdl2.SDLK_BACKSPACE: "select", sdl2.SDLK_h: "ps",
}
STICK_KEYS = {"left-stick": (sdl2.SDLK_a, sdl2.SDLK_d, sdl2.SDLK_w, sdl2.SDLK_s),
              "right-stick": (sdl2.SDLK_j, sdl2.SDLK_l, sdl2.SDLK_i, sdl2.SDLK_k)}
MIN_HOLD = 0.06  # every tap is held at least 60 ms so the Vita's input polling sees it

def stick_value(x, y, deadzone):
    """SDL axes (-32768..32767) -> Vita (0..255, 128 centre) or None inside the deadzone."""
    fx, fy = x / 32767.0, y / 32767.0
    mag = (fx * fx + fy * fy) ** 0.5
    if mag < deadzone:
        return None
    k = min(1.0, (mag - deadzone) / (1 - deadzone)) / mag
    to = lambda v: max(0, min(255, int(round(128 + v * k * 127.5))))
    return (to(fx), to(fy))

# ----------------------------------------------------------------------------- app
class App:
    def __init__(self, a):
        self.a = a
        self.link = VitaLink(a.host, a.port, dry_run=a.dry_run)
        self.cap, self.cap_err, self.next_cap_try = None, "", 0.0
        self.overlay = True; self.overlay_until = time.monotonic() + 6
        self.smooth = a.smooth
        self.fullscreen = a.fullscreen
        self.keys = set(); self.tap_until = {}
        self.fingers = {}; self.mouse_front = None; self.mouse_rear = None
        self.pad = None
        self.sel_down_t = None; self.sel_combo = False; self.sel_tap_until = 0.0
        self.prev_pad = {}
        self.exit_hold_t = None
        self.running = True
        self.fps, self.frames, self.fps_t, self.age_ms = 0.0, 0, time.monotonic(), None
        self.have_frame = False
        self.last_mouse_move = 0.0
        self.test_events = []
        self.trackpad = {}

    # -- video
    def try_open_capture(self):
        now = time.monotonic()
        if self.cap or self.a.no_video or now < self.next_cap_try:
            return
        self.next_cap_try = now + 2.0
        dev = self.a.device or find_vita_device()
        if not dev:
            self.cap_err = "NO VITA VIDEO - PLUG VITA IN BY USB"; return
        try:
            self.cap = VitaCapture(dev, fps=self.a.fps); self.cap_err = ""
        except Exception as e:
            self.cap = None; self.cap_err = ("VIDEO ERROR: %s" % e)[:60]

    def pump_video(self):
        if not self.cap:
            return
        try:
            got = self.cap.latest()
        except OSError as e:  # unplugged
            self.cap.close(); self.cap = None; self.have_frame = False; self.cap_err = "VIDEO LOST (%s)" % e.strerror; return
        if got:
            idx, ts = got
            sdl2.SDL_UpdateTexture(self.tex, None, ctypes.c_void_p(self.cap.ptr(idx)), self.cap.pitch)
            self.cap.requeue(idx)
            self.have_frame = True
            self.frames += 1
            self.age_ms = (time.clock_gettime(time.CLOCK_MONOTONIC) - ts) * 1000 if ts > 0 else None

    # -- geometry
    def dst_rect(self):
        w, h = ctypes.c_int(), ctypes.c_int()
        sdl2.SDL_GetRendererOutputSize(self.ren, ctypes.byref(w), ctypes.byref(h))
        s = min(w.value / VITA_W, h.value / VITA_H)
        dw, dh = int(VITA_W * s), int(VITA_H * s)
        return sdl2.SDL_Rect((w.value - dw) // 2, (h.value - dh) // 2, dw, dh), w.value, h.value

    def to_touch(self, px, py):
        r, _, _ = self.dst_rect()
        if r.w == 0 or not (r.x <= px < r.x + r.w and r.y <= py < r.y + r.h):
            return None
        return (int((px - r.x) * TOUCH_W / r.w), int((py - r.y) * TOUCH_H / r.h))

    def win_to_px(self, x, y):  # window coords -> renderer pixels (HiDPI safe)
        ww, wh, rw, rh = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        sdl2.SDL_GetWindowSize(self.win, ctypes.byref(ww), ctypes.byref(wh))
        sdl2.SDL_GetRendererOutputSize(self.ren, ctypes.byref(rw), ctypes.byref(rh))
        return x * rw.value / max(1, ww.value), y * rh.value / max(1, wh.value)

    # -- input
    def tap(self, name, now):
        self.tap_until[name] = now + MIN_HOLD

    def set_fullscreen(self, on):
        self.fullscreen = on
        sdl2.SDL_SetWindowFullscreen(self.win, sdl2.SDL_WINDOW_FULLSCREEN_DESKTOP if on else 0)

    def toggle_overlay(self):
        self.overlay = not self.overlay; self.overlay_until = 0

    def toggle_smooth(self):
        self.smooth = not self.smooth
        sdl2.SDL_SetTextureScaleMode(self.tex, sdl2.SDL_ScaleModeLinear if self.smooth else sdl2.SDL_ScaleModeNearest)

    def handle_event(self, e, now):
        t = e.type
        if t == sdl2.SDL_QUIT:
            self.running = False
        elif t == sdl2.SDL_KEYDOWN and not e.key.repeat:
            k = e.key.keysym.sym
            if k == sdl2.SDLK_ESCAPE and self.pad is None: self.running = False  # with a pad (Steam desktop layout maps B to Esc) use Select+Start
            elif k in (sdl2.SDLK_F11, sdl2.SDLK_f): self.set_fullscreen(not self.fullscreen)
            elif k == sdl2.SDLK_F1: self.toggle_overlay()
            elif k == sdl2.SDLK_F2: self.toggle_smooth()
            else:
                self.keys.add(k)
                if k in KEYMAP: self.tap(KEYMAP[k], now)
        elif t == sdl2.SDL_KEYUP:
            self.keys.discard(e.key.keysym.sym)
        elif t == sdl2.SDL_CONTROLLERDEVICEADDED and self.pad is None:
            self.pad = sdl2.SDL_GameControllerOpen(e.cdevice.which)
        elif t == sdl2.SDL_CONTROLLERDEVICEREMOVED and self.pad is not None:
            sdl2.SDL_GameControllerClose(self.pad); self.pad = None; self.open_first_pad()
        elif t in (sdl2.SDL_FINGERDOWN, sdl2.SDL_FINGERMOTION):  # Deck touchscreen -> front touch
            w, h = ctypes.c_int(), ctypes.c_int()
            sdl2.SDL_GetRendererOutputSize(self.ren, ctypes.byref(w), ctypes.byref(h))
            pos = self.to_touch(e.tfinger.x * w.value, e.tfinger.y * h.value)
            fid = e.tfinger.fingerId
            if pos is None:
                self.fingers.pop(fid, None)
            elif fid in self.fingers or len(self.fingers) < 3:
                self.fingers[fid] = pos
        elif t == sdl2.SDL_FINGERUP:
            self.fingers.pop(e.tfinger.fingerId, None)
        elif t == sdl2.SDL_MOUSEMOTION and e.motion.which != sdl2.SDL_TOUCH_MOUSEID:
            self.last_mouse_move = now
            pos = self.to_touch(*self.win_to_px(e.motion.x, e.motion.y))
            if self.mouse_front is not None and pos: self.mouse_front = pos
            if self.mouse_rear is not None and pos: self.mouse_rear = pos
        elif t == sdl2.SDL_MOUSEBUTTONDOWN and e.button.which != sdl2.SDL_TOUCH_MOUSEID:
            pos = self.to_touch(*self.win_to_px(e.button.x, e.button.y))
            if pos and e.button.button == sdl2.SDL_BUTTON_LEFT: self.mouse_front = pos
            if pos and e.button.button == sdl2.SDL_BUTTON_RIGHT: self.mouse_rear = pos
        elif t == sdl2.SDL_MOUSEBUTTONUP and e.button.which != sdl2.SDL_TOUCH_MOUSEID:
            if e.button.button == sdl2.SDL_BUTTON_LEFT: self.mouse_front = None
            if e.button.button == sdl2.SDL_BUTTON_RIGHT: self.mouse_rear = None
        elif t in (sdl2.SDL_CONTROLLERTOUCHPADDOWN, sdl2.SDL_CONTROLLERTOUCHPADMOTION):  # raw Deck trackpads -> rear touch
            tp = e.ctouchpad
            half = 0 if tp.touchpad == 0 else 1
            self.trackpad[tp.touchpad] = (int((half + tp.x) * TOUCH_W / 2), int(tp.y * TOUCH_H))
        elif t == sdl2.SDL_CONTROLLERTOUCHPADUP:
            self.trackpad.pop(e.ctouchpad.touchpad, None)

    def open_first_pad(self):
        for i in range(sdl2.SDL_NumJoysticks()):
            if sdl2.SDL_IsGameController(i):
                self.pad = sdl2.SDL_GameControllerOpen(i); return

    def build_desired(self, now):
        d = {}
        btn = lambda n: d.__setitem__("btn:" + n, True)
        for k, n in KEYMAP.items():
            if k in self.keys: btn(n)
        for stick, (kl, kr, ku, kd) in STICK_KEYS.items():
            x = (kr in self.keys) - (kl in self.keys); y = (kd in self.keys) - (ku in self.keys)
            if x or y:
                d["stick:" + stick] = (int(128 + x * 127.5) if x > 0 else (0 if x < 0 else 128),
                                       int(128 + y * 127.5) if y > 0 else (0 if y < 0 else 128))
        rear = {}
        if self.pad:
            gb = lambda b: sdl2.SDL_GameControllerGetButton(self.pad, b) == 1
            ga = lambda ax: sdl2.SDL_GameControllerGetAxis(self.pad, ax)
            sel = gb(sdl2.SDL_CONTROLLER_BUTTON_BACK)
            edge = lambda b: gb(b) and not self.prev_pad.get(b)
            combo_btns = (sdl2.SDL_CONTROLLER_BUTTON_X, sdl2.SDL_CONTROLLER_BUTTON_Y, sdl2.SDL_CONTROLLER_BUTTON_A, sdl2.SDL_CONTROLLER_BUTTON_START)
            if sel:
                if self.sel_down_t is None: self.sel_down_t, self.sel_combo = now, False
                if edge(sdl2.SDL_CONTROLLER_BUTTON_Y): self.toggle_overlay(); self.sel_combo = True
                if edge(sdl2.SDL_CONTROLLER_BUTTON_X): self.tap("ps", now); self.sel_combo = True
                if edge(sdl2.SDL_CONTROLLER_BUTTON_A): self.toggle_smooth(); self.sel_combo = True
                if gb(sdl2.SDL_CONTROLLER_BUTTON_START):
                    self.sel_combo = True
                    self.exit_hold_t = self.exit_hold_t or now
                    if now - self.exit_hold_t > 1.5: self.running = False
                else:
                    self.exit_hold_t = None
            else:
                if self.sel_down_t is not None and not self.sel_combo: self.tap("select", now)
                self.sel_down_t, self.exit_hold_t = None, None
            for b, n in PAD_BUTTONS:
                if sel and b in combo_btns:
                    continue
                if gb(b): btn(n)
            if gb(sdl2.SDL_CONTROLLER_BUTTON_PADDLE1):  # raw Deck back paddle R4 -> PS (if SDL sees it)
                btn("ps")
            for b in [x for x, _ in PAD_BUTTONS] + [sdl2.SDL_CONTROLLER_BUTTON_BACK]:
                self.prev_pad[b] = gb(b)
            for stick, ax, ay in (("left-stick", sdl2.SDL_CONTROLLER_AXIS_LEFTX, sdl2.SDL_CONTROLLER_AXIS_LEFTY),
                                  ("right-stick", sdl2.SDL_CONTROLLER_AXIS_RIGHTX, sdl2.SDL_CONTROLLER_AXIS_RIGHTY)):
                v = stick_value(ga(ax), ga(ay), self.a.deadzone)
                if v: d["stick:" + stick] = v
            if ga(sdl2.SDL_CONTROLLER_AXIS_TRIGGERLEFT) > 16000: rear["L2"] = True
            if ga(sdl2.SDL_CONTROLLER_AXIS_TRIGGERRIGHT) > 16000: rear["R2"] = True
            if gb(sdl2.SDL_CONTROLLER_BUTTON_LEFTSTICK): rear["L3"] = True
            if gb(sdl2.SDL_CONTROLLER_BUTTON_RIGHTSTICK): rear["R3"] = True
        for n, until in list(self.tap_until.items()):
            if now < until: btn(n)
            else: del self.tap_until[n]
        for z in rear:
            slot, x, y = REAR_ZONES[z]
            d["touch:rear-touch %d" % slot] = (x, y)
        rp = self.mouse_rear or next(iter(self.trackpad.values()), None)
        if rp: d["touch:rear-touch 3"] = rp
        slots = list(self.fingers.values())[:3]
        for i, pos in enumerate(slots):
            d["touch:front-touch %d" % i] = pos
        if self.mouse_front: d["touch:front-touch 3"] = self.mouse_front
        return d

    # -- drawing
    def draw_overlay(self, now):
        lk = self.link
        net = {"ok": "NET OK", "dry-run": "NET DRY-RUN", "offline": "NET OFFLINE", "reconnecting": "NET RECONNECTING",
               "connecting": "NET CONNECTING"}.get(lk.status, lk.status.upper())
        lines = ["VITA LINK %s  %s" % (VERSION, self.a.host),
                 "%s  CMD %s MS" % (net, "%.1f" % lk.rtt if lk.rtt else "--"),
                 ("VIDEO %.0f FPS  AGE %s MS" % (self.fps, "%.0f" % self.age_ms if self.age_ms is not None else "--")) if self.cap else (self.cap_err or "VIDEO OFF"),
                 "PAD %s  SCALE %s" % ("YES" if self.pad else "NONE", "SMOOTH" if self.smooth else "NEAREST"),
                 "SELECT+Y OVERLAY  SELECT+X PS  SELECT+A SCALE",
                 "HOLD SELECT+START = EXIT   (PC: F1 F2 F11 ESC)"]
        s = 3; lh = 8 * s
        bw = max(len(l) for l in lines) * 4 * s + 24; bh = len(lines) * lh + 16
        sdl2.SDL_SetRenderDrawBlendMode(self.ren, sdl2.SDL_BLENDMODE_BLEND)
        sdl2.SDL_SetRenderDrawColor(self.ren, 0, 0, 0, 170)
        sdl2.SDL_RenderFillRect(self.ren, sdl2.SDL_Rect(10, 10, bw, bh))
        for i, l in enumerate(lines):
            col = (255, 255, 255)
            if i == 1: col = (120, 255, 120) if lk.status in ("ok", "dry-run") else (255, 140, 100)
            draw_text(self.ren, 22, 18 + i * lh, l, s, col)

    def render(self, now):
        sdl2.SDL_SetRenderDrawColor(self.ren, 0, 0, 0, 255)
        sdl2.SDL_RenderClear(self.ren)
        r, w, h = self.dst_rect()
        if self.have_frame:
            sdl2.SDL_RenderCopy(self.ren, self.tex, None, r)
        else:
            msg = self.cap_err or ("WAITING FOR VIDEO" if not self.a.no_video else "VIDEO OFF")
            draw_text(self.ren, max(10, w // 2 - len(msg) * 8), h // 2, msg, 4, (200, 200, 200))
        if self.fullscreen and now - self.last_mouse_move < 2.0:  # trackpad cursor while fullscreen
            mx, my = ctypes.c_int(), ctypes.c_int(); sdl2.SDL_GetMouseState(ctypes.byref(mx), ctypes.byref(my))
            px, py = self.win_to_px(mx.value, my.value)
            sdl2.SDL_SetRenderDrawColor(self.ren, 255, 255, 0, 255)
            sdl2.SDL_RenderFillRect(self.ren, sdl2.SDL_Rect(int(px) - 8, int(py) - 1, 17, 3))
            sdl2.SDL_RenderFillRect(self.ren, sdl2.SDL_Rect(int(px) - 1, int(py) - 8, 3, 17))
        if self.overlay or now < self.overlay_until:
            self.draw_overlay(now)

    def run(self):
        a = self.a
        sdl2.SDL_SetHint(sdl2.SDL_HINT_TOUCH_MOUSE_EVENTS, b"0")
        sdl2.SDL_SetHint(b"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", b"1")
        sdl2.SDL_SetHint(b"SDL_VIDEO_X11_NET_WM_BYPASS_COMPOSITOR", b"0")
        if sdl2.SDL_Init(sdl2.SDL_INIT_VIDEO | sdl2.SDL_INIT_GAMECONTROLLER | sdl2.SDL_INIT_EVENTS) != 0:
            print("SDL init failed:", sdl2.SDL_GetError().decode()); return 1
        flags = sdl2.SDL_WINDOW_RESIZABLE | sdl2.SDL_WINDOW_ALLOW_HIGHDPI | (sdl2.SDL_WINDOW_FULLSCREEN_DESKTOP if self.fullscreen else 0)
        self.win = sdl2.SDL_CreateWindow(b"Vita Link", sdl2.SDL_WINDOWPOS_CENTERED, sdl2.SDL_WINDOWPOS_CENTERED, a.size[0], a.size[1], flags)
        rflags = sdl2.SDL_RENDERER_ACCELERATED | (0 if a.no_vsync else sdl2.SDL_RENDERER_PRESENTVSYNC)
        self.ren = sdl2.SDL_CreateRenderer(self.win, -1, rflags) or sdl2.SDL_CreateRenderer(self.win, -1, 0)
        info = sdl2.SDL_RendererInfo(); sdl2.SDL_GetRendererInfo(self.ren, ctypes.byref(info))
        self.renderer_name = info.name.decode()
        sdl2.SDL_SetYUVConversionMode(0)  # SDL_YUV_CONVERSION_JPEG = 0  # Vita sends full-range BT.601
        self.tex = sdl2.SDL_CreateTexture(self.ren, sdl2.SDL_PIXELFORMAT_NV12, sdl2.SDL_TEXTUREACCESS_STREAMING, VITA_W, VITA_H)
        sdl2.SDL_SetTextureScaleMode(self.tex, sdl2.SDL_ScaleModeLinear if self.smooth else sdl2.SDL_ScaleModeNearest)
        self.open_first_pad()
        self.link.start()
        print("Vita Link %s: renderer=%s host=%s pad=%s" % (VERSION, self.renderer_name, a.host,
              sdl2.SDL_GameControllerName(self.pad).decode() if self.pad else "none"), flush=True)
        t_start = time.monotonic()
        ev = sdl2.SDL_Event()
        pending = sorted(self.test_events)
        while self.running:
            now = time.monotonic()
            while pending and now - t_start >= pending[0][0]:  # scripted key events for testing
                _, kind, key = pending.pop(0)
                te = sdl2.SDL_Event(); te.type = sdl2.SDL_KEYDOWN if kind == "down" else sdl2.SDL_KEYUP
                te.key.keysym.sym = key; te.key.repeat = 0
                sdl2.SDL_PushEvent(ctypes.byref(te))
            while sdl2.SDL_PollEvent(ctypes.byref(ev)):
                self.handle_event(ev, now)
            self.try_open_capture()
            self.pump_video()
            self.link.update(self.build_desired(now))
            self.render(now)
            sdl2.SDL_RenderPresent(self.ren)
            if now - self.fps_t >= 1.0:
                self.fps, self.frames, self.fps_t = self.frames / (now - self.fps_t), 0, now
            if a.no_vsync: time.sleep(0.002)
            if a.quit_after and now - t_start > a.quit_after:
                if a.dump: self.dump(a.dump)
                self.running = False
        self.link.update({}); time.sleep(0.15); self.link.stop()
        if a.verbose:
            for entry in self.link.log:
                print("[sent]", entry, flush=True)
        if self.cap: self.cap.close()
        sdl2.SDL_Quit()
        return 0

    def dump(self, path):
        _, w, h = self.dst_rect()
        surf = sdl2.SDL_CreateRGBSurfaceWithFormat(0, w, h, 32, sdl2.SDL_PIXELFORMAT_ARGB8888)
        self.render(time.monotonic())
        sdl2.SDL_RenderReadPixels(self.ren, None, sdl2.SDL_PIXELFORMAT_ARGB8888, surf.contents.pixels, surf.contents.pitch)
        import sdl2.sdlimage as img
        img.IMG_SavePNG(surf, path.encode()); sdl2.SDL_FreeSurface(surf)
        print("dumped", path, flush=True)

def main():
    ap = argparse.ArgumentParser(description="Vita Link: Vita screen + controls on a Steam Deck / PC")
    ap.add_argument("--host", default=os.environ.get("VITA_IP", "192.168.1.100"))
    ap.add_argument("--port", type=int, default=1338)
    ap.add_argument("--device", help="force /dev/videoN (default: find 'PSVita')")
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--fullscreen", action="store_true")
    ap.add_argument("--smooth", action="store_true", help="smooth (linear) scaling; default nearest")
    ap.add_argument("--deadzone", type=float, default=0.15)
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--no-vsync", action="store_true")
    ap.add_argument("--verbose", action="store_true", help="print every command line sent, with round-trip ms")
    ap.add_argument("--dry-run", action="store_true", help="print commands instead of sending them")
    ap.add_argument("--size", default="960x544", help="window size when not fullscreen, e.g. 1280x800")
    ap.add_argument("--quit-after", type=float, default=0, help=argparse.SUPPRESS)
    ap.add_argument("--dump", help=argparse.SUPPRESS)
    ap.add_argument("--test-keys", default="", help=argparse.SUPPRESS)  # e.g. "1.0:down:DOWN,1.1:up:DOWN"
    a = ap.parse_args()
    a.size = tuple(int(v) for v in a.size.lower().split("x"))
    app = App(a)
    for item in filter(None, a.test_keys.split(",")):
        t, kind, name = item.split(":")
        app.test_events.append((float(t), kind, sdl2.SDL_GetKeyFromName(name.encode())))
    return app.run()

if __name__ == "__main__":
    sys.exit(main())
