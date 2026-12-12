#!/usr/bin/env python3
# Vita Link v0.6.0-dev - see the PS Vita screen (vitastream USB video/audio) and control the Vita
# over the same USB cable (vitastream-vitalink plugin) or over Wi-Fi (vitacompanion),
# from a Steam Deck or a Linux PC.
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
# Uses PySDL2 (public domain / zlib) and SDL2 (zlib) from the bundled pysdl2-dll wheel,
# and pyusb (BSD-3-Clause, bundled in vendor/) with the system libusb-1.0 (LGPL) for USB controls.
# Video is read straight from V4L2 with ctypes (no OBS code, no OpenCV).
import argparse, atexit, collections, signal, ctypes, errno, fcntl, glob, mmap, os, shlex, socket, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor"))
if os.environ.get("VITALINK_SYSTEM_SDL") == "1":
    os.environ["PYSDL2_DLL_PATH"] = "system"
import warnings; warnings.filterwarnings("ignore", message="Using SDL2 binaries")
import sdl2
sys.path.insert(0, HERE)
from vitalink_audio import AudioRoute
from vitalink_mirror_mode import MirrorWorker
import vitalink_platform
import vitalink_usbinput as usbin
import vitalink_mapping as vmap

VERSION = "0.6.0-dev"
CONTROL_TICK_S = 0.004   # frame-generation mode: control/input tick (about 250 Hz), independent of presents
VITA_W, VITA_H = 960, 544
# Sizes vitastream offers at 60 fps (NV12). 960x544 needs ~47 MB/s, more than the Vita's ~41-45 MB/s USB
# ceiling, so it tops out around 50-57 fps; 864x488 (~38 MB/s) fits a full, evenly paced 60.
CAPTURE_SIZES = ((960, 544), (896, 504), (864, 488), (480, 272))
# Select+B cycles these (name, size, fps). SMOOTH fits the USB link for a real, even 60;
# 30 FPS is full size and perfectly even for 30 fps games.
VIDEO_MODES = (("FULL", (960, 544), 60), ("SMOOTH", (864, 488), 60), ("30 FPS", (960, 544), 30))
OLD_SCREEN_MARK_FILE = ".vita-screen-off"   # v0.4.3 leftover (vitacompanion screen off is gone); removed at start
VIDEO_MODE_FILE = ".video-mode"   # remembers the last Select+B pick (VIDEO_REMEMBER=0 turns it off)

def video_mode_name(size, fps):
    for name, sz, f in VIDEO_MODES:
        if sz == tuple(size) and f == fps: return name
    return "CUSTOM"
TOUCH_W, TOUCH_H = 1920, 1088

def fps_from_env(environ=None):
    """v0.5.3: VITALINK_FPS=30|60 (set by run-lsfg.sh from LSFG_FPS) picks the video rate for this launch only;
    an explicit --fps still wins and the remembered Select+B mode file is left alone."""
    v = ((os.environ if environ is None else environ).get("VITALINK_FPS") or "").strip()
    return int(v) if v in ("30", "60") else None

def gl_renderer_string():
    """The OpenGL renderer string of the current context, e.g. 'zink Vulkan 1.4(AMD ... RADV VANGOGH)' when
    Zink is active (frame generation needs that), or '?'. Needs the SDL renderer's context to be current."""
    try:
        gs = ctypes.CFUNCTYPE(ctypes.c_char_p, ctypes.c_uint)(sdl2.SDL_GL_GetProcAddress(b"glGetString"))
        return (gs(0x1F01) or b"?").decode(errors="replace")
    except Exception:
        return "?"

# ----------------------------------------------------------------------------- V4L2 capture
c_u32, c_u8 = ctypes.c_uint32, ctypes.c_uint8
def _IOC(d, nr, size): return (d << 30) | (size << 16) | (ord("V") << 8) | nr
def lsfg_paced_from_env(environ=None):
    """v0.5.3: True only when started through run-lsfg.sh (VITALINK_LSFG set) and VITALINK_PACED is not 0/off:
    the window then presents only when there is something new to show (see PresentPacer). Plain
    run-vitalink.sh never sets VITALINK_LSFG, so normal runs are unchanged."""
    e = os.environ if environ is None else environ
    if not (e.get("VITALINK_LSFG") or "").strip():
        return False
    return (e.get("VITALINK_PACED") or "1").strip().lower() not in ("0", "off", "no", "false")


class PresentPacer:
    """Decides, once per control tick, whether this tick should draw and present a picture.

    Frame generation (lsfg-vk) turns EVERY present into a source frame. Presenting on every loop pass
    (repeated Vita frames included) feeds it duplicates and, with a non-vsync present mode, made the loop
    spin at 150+ passes a second. Present when:
      * a new Vita video frame arrived, or
      * what the window shows changed (overlay on/off, text, toast, cursor: the 'ui signature'), or
      * the picture has not been refreshed for HEARTBEAT_S (keeps the window alive), or
      * `always` (mapper, doctor, Mirror: not video, drawn the old way, once per pass).
    Pure logic with the clock passed in, so it is unit-tested without a window."""
    HEARTBEAT_S = 0.5

    def __init__(self):
        self.last_present = None
        self.last_sig = None
        self.presents = self.new_frame_presents = self.ui_presents = self.heartbeat_presents = 0

    def due(self, now, new_frame, sig, always=False):
        if always:
            reason = "always"
        elif self.last_present is None:
            reason = "first"
        elif new_frame:
            reason = "frame"
        elif sig != self.last_sig:
            reason = "ui"
        elif now - self.last_present >= self.HEARTBEAT_S:
            reason = "heartbeat"
        else:
            return None
        return reason

    def done(self, now, reason, sig):
        self.last_present, self.last_sig = now, sig
        self.presents += 1
        if reason == "frame": self.new_frame_presents += 1
        elif reason == "ui": self.ui_presents += 1
        elif reason == "heartbeat": self.heartbeat_presents += 1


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
        if ("psvita" in name or "vitastream" in name) and idx == "0":  # udcd_uvc or the vitastream fork
            return "/dev/" + os.path.basename(d)
    return None

class VitaCapture:
    def __init__(self, dev, w=VITA_W, h=VITA_H, fps=60, nbuf=4):
        self.fd = os.open(dev, os.O_RDWR | os.O_NONBLOCK)
        self.bufs = []
        self.stamps, self.superseded = [], 0   # every dequeued frame's driver timestamp; frames replaced before display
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
                self.requeue(got[0]); self.superseded += 1
            got = (b.index, b.timestamp.sec + b.timestamp.usec / 1e6)
            self.stamps.append(got[1])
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
    so we keep one connection pre-opened and waiting. Several changes go out together as one
    ';'-joined line, and only the newest stick position is ever sent (old ones are dropped).

    v0.2 traffic diet (see the design notes):
      * sticks are sent at most STICK_HZ times a second (30 by default, 60 was v0.1) and are
        rounded to STICK_STEP so tiny wobbles don't cost a packet;
      * if the Vita answers slowly (median > 25 ms over the last 2 s) stick updates back off to
        20 Hz, and to 12 Hz past 45 ms, until it recovers; buttons are never delayed;
      * we half-close the socket after sending (SHUT_WR) so the closed-connection bookkeeping
        (TIME_WAIT) stays on the Deck instead of piling up inside the Vita's small network stack."""

    def __init__(self, host, port=1338, dry_run=False, stick_hz=30, stick_step=2, logger=None):
        super().__init__(daemon=True)
        self.host, self.port, self.dry = host, port, dry_run
        self.base_interval = 1.0 / max(1, stick_hz)
        self.stick_interval = self.base_interval
        self.stick_step = max(1, stick_step)
        self.logger = logger
        self.cv = threading.Condition()
        self.desired, self.sent = {}, None  # None = unknown -> resync with "release all"
        self.sock, self.sock_t = None, 0.0
        self.running = True
        self.status, self.rtt, self.last_line, self.last_err = "connecting", None, "", ""
        self.sent_count = 0
        self.last_stick_send = 0.0
        self.log = collections.deque(maxlen=2000)   # v0.1 kept every line forever (slow memory leak)
        self.acks = collections.deque(maxlen=4000)  # (monotonic time, ms)
        self.backoff_level = 0
        self.errors = 0
        self.paused = False                  # v0.4: USB controls active -> Wi-Fi sends nothing at all
        self.idle = threading.Event()        # set once paused AND everything we pressed is released
        self.oob = []                        # v0.4.3: one-off commands (Vita screen) sent on our warm socket

    def update(self, desired):
        with self.cv:
            if desired != self.desired:
                self.desired = dict(desired); self.cv.notify()

    # -- stats for the overlay
    def stats(self, window=5.0):
        now = time.monotonic()
        ms = sorted(v for t, v in self.acks if now - t <= window)
        if not ms:
            return None, None, 0.0
        return ms[len(ms) // 2], ms[-1], len(ms) / window

    def _adapt(self, now):
        ms = sorted(v for t, v in self.acks if now - t <= 2.0)
        med = ms[len(ms) // 2] if len(ms) >= 4 else 0
        level = 2 if med > 45 else 1 if med > 25 else 0
        if level != self.backoff_level and self.logger:
            self.logger("backoff level %d -> %d (median ack %.1f ms over 2 s)" % (self.backoff_level, level, med))
        self.backoff_level = level
        self.stick_interval = max(self.base_interval, (0, 1 / 20.0, 1 / 12.0)[level])

    def _quant(self, v):
        q = self.stick_step
        if v is None or q <= 1:
            return v
        f = lambda c: 128 if abs(c - 128) < q else min(255, max(0, int(round(c / q)) * q)) if 0 < c < 255 else c
        return (f(v[0]), f(v[1]))

    def _diff(self, now):
        want, have = self.desired, (self.sent or {})
        cmds = [] if self.sent is not None else ["release all"]
        stick_ok = now - self.last_stick_send >= self.stick_interval
        new = dict(have)
        for k in sorted(set(want) | set(have)):
            w, h = want.get(k), have.get(k)
            kind, name = k.split(":", 1)
            if w is False: w = None  # "not pressed" == absent
            if kind == "stick":
                w = self._quant(w)
            if w == h:
                continue
            # a moving stick waits for its time slot; a stick going back to centre never waits
            if kind == "stick" and w is not None and h is not None and not stick_ok:
                continue
            if kind == "btn":
                cmds.append(("press " if w else "release ") + name)
            elif kind == "stick":
                cmds.append("release %s" % name if w is None else "press %s %d %d" % (name, w[0], w[1]))
                self.last_stick_send = now
            else:  # touch: "front-touch 0" / "rear-touch 2"
                cmds.append("release %s" % name if w is None else "press %s %d %d" % (name, w[0], w[1]))
            if w is None:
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
        try:
            self.sock.shutdown(socket.SHUT_WR)  # tested on the real Vita: reply still arrives
        except OSError:
            pass
        reply = b""
        self.sock.settimeout(1.5)
        while True:
            d = self.sock.recv(4096)
            if not d:
                break
            reply += d
        self._drop()
        return (time.perf_counter() - t0) * 1000, reply.decode(errors="replace")

    def pause(self):
        """Stop using Wi-Fi. The thread releases anything it pressed, closes the socket, then sets idle."""
        with self.cv:
            self.idle.clear(); self.paused = True; self.cv.notify()

    def resume(self):
        with self.cv:
            self.paused = False; self.idle.clear()
            self.sent = None          # start with "release all" (also clears anything USB left behind)
            self.status = "connecting"; self.cv.notify()

    def _pause_step(self):
        if self.sent and not self.dry:  # something is held over Wi-Fi: release it before USB takes over
            try:
                if self.sock is None: self._connect()
                self._send_line("release all\n")
                if self.logger: self.logger("wifi paused: release all sent")
            except OSError as e:
                if self.logger: self.logger("wifi paused: release all failed (%s)" % e)
        self.sent = {}
        self._drop()
        self.status = "paused"
        self.idle.set()

    def run(self):
        backoff = 0.0
        while self.running:
            with self.cv:
                self.cv.wait(timeout=0.005)
            now = time.monotonic()
            if self.paused:
                if not self.idle.is_set(): self._pause_step()
                time.sleep(0.02)
                continue
            if self.dry:
                cmds, new = self._diff(now)
                if cmds:
                    line = "; ".join(cmds); self.log.append(line); print("[dry-run]", line, flush=True)
                    if self.logger: self.logger("dry-run | %s" % line)
                    self.sent, self.last_line, self.status, self.sent_count = new, line, "dry-run", self.sent_count + 1
                continue
            if self.sock is None:
                if now < backoff:
                    continue
                try:
                    self._connect(); backoff = 0.0
                    if self.status != "ok":
                        if self.logger: self.logger("connected to %s:%d" % (self.host, self.port))
                        self.status = "ok"
                except OSError as e:
                    if self.status != "offline" and self.logger: self.logger("offline: %s" % e)
                    self.status, self.last_err, self.sent = "offline", str(e), None
                    backoff = now + 1.0
                    continue
            elif now - self.sock_t > 10.0:  # vitacompanion drops idle clients after 15 s
                self._drop(); continue
            if self.oob:   # vitacompanion serves one connection at a time, so share ours instead of opening a 2nd
                line, done, out = self.oob.pop(0)
                try: out.append(self._send_line(line.strip() + "\n")[1])
                except OSError as e:
                    out.append(e); self._drop()
                done.set(); continue
            self._adapt(now)
            cmds, new = self._diff(now)
            if not cmds:
                continue
            line = "; ".join(cmds) + "\n"
            try:
                rtt, reply = self._send_line(line)
                self.rtt = rtt if self.rtt is None else self.rtt * 0.8 + rtt * 0.2
                self.acks.append((time.monotonic(), rtt))
                self.sent, self.last_line, self.sent_count = new, line.strip(), self.sent_count + 1
                rs = reply.strip().replace("\n", " | ")
                self.log.append((line.strip(), round(rtt, 1), rs))
                if self.logger: self.logger("%6.1f ms | %s | %s" % (rtt, line.strip(), rs))
                if "rror" in reply:
                    self.last_err = reply.strip()[:80]
            except OSError as e:
                self.errors += 1
                if self.logger: self.logger("send failed (%s) | %s" % (e, line.strip()))
                self._drop(); self.status, self.last_err, self.sent = "reconnecting", str(e), None

    def command(self, line, timeout=3.0):
        """Send one extra command line. Uses this link's socket while Wi-Fi controls are live (a separate
        connection would wait behind our idle one), else a short connection of its own."""
        if self.paused or self.dry or not self.running or not self.is_alive():
            return vita_command(self.host, self.port, line)
        done, out = threading.Event(), []
        self.oob.append((line, done, out))
        with self.cv: self.cv.notify()
        if not done.wait(timeout):
            raise OSError("timed out waiting for the Wi-Fi link")
        if isinstance(out[0], Exception): raise out[0]
        return out[0].strip()

    def stop(self):
        self.running = False
        if self.paused and self.idle.is_set():
            return  # Wi-Fi never pressed anything since USB took over; don't touch the network
        if not self.dry:
            try:
                self._drop(); self._connect(); self._send_line("release all\n")
            except OSError:
                pass

class Controls:
    """v0.4: picks ONE transport for the controls and keeps it.

    CONTROLS=auto (default): USB when the Vita runs the vitastream-vitalink plugin (vendor
    interface present) and the device is accessible, else Wi-Fi. USB is re-checked every 2 s
    while on Wi-Fi. Switching is a handshake, never an overlap: Wi-Fi releases everything and
    goes quiet BEFORE the first USB packet; USB sends NEUTRAL (or is gone, and the Vita's 250 ms
    watchdog releases) BEFORE Wi-Fi resumes with "release all".
    CONTROLS=usb: USB only (Wi-Fi never used). CONTROLS=wifi: exactly v0.3."""

    RETRY_S = 2.0

    def __init__(self, mode, wifi, logger=None):
        self.mode = mode if mode in ("auto", "usb", "wifi") else "auto"
        self.wifi, self.logger = wifi, logger
        self.usb = None
        self.active = "wifi" if self.mode == "wifi" else "none"
        self.usb_reason = "off" if self.mode == "wifi" else "checking"
        self.next_try = 0.0
        self.pending_usb = None   # opened sender waiting for Wi-Fi to go idle
        self.last_reason_logged = None
        if self.mode == "usb":
            wifi.pause()

    def _log(self, msg):
        if self.logger: self.logger(msg)
        print("controls:", msg, flush=True)

    def _try_usb(self, now):
        self.next_try = now + self.RETRY_S
        snd = usbin.UsbInputSender(log=self._log)
        snd.reconnect = False
        try:
            snd.open()
        except usbin.UsbUnavailable as e:
            self.usb_reason = e.reason
            if e.reason != self.last_reason_logged:
                self._log("USB controls unavailable: %s" % e); self.last_reason_logged = e.reason
            return None
        except Exception as e:  # never let USB problems take the app down
            self.usb_reason = "error"
            if "error" != self.last_reason_logged:
                self._log("USB controls error: %s" % e); self.last_reason_logged = "error"
            return None
        self.last_reason_logged = None
        return snd

    def tick(self, now, desired):
        if self.mode == "wifi":
            self.wifi.update(desired); return
        # USB running: feed it, or notice it died
        if self.usb is not None:
            if self.usb.alive():
                self.usb.set_state(usbin.state_from_desired(desired)); return
            self._log("USB controls lost (%s)" % (self.usb.last_err or "thread ended"))
            try: self.usb.stop()
            except Exception: pass
            self.usb, self.usb_reason = None, "lost"
            self.next_try = now + self.RETRY_S
            if self.mode == "auto":
                self.wifi.resume(); self.active = "wifi"
            else:
                self.active = "none"
        # an opened sender waiting for the Wi-Fi handshake
        if self.pending_usb is not None:
            if self.wifi.idle.is_set():
                snd, self.pending_usb = self.pending_usb, None
                snd.state = usbin.state_from_desired(desired)
                snd.display = self.display
                try:
                    snd.start()
                except Exception as e:
                    self._log("USB start failed: %s" % e); snd.close_device()
                    if self.mode == "auto": self.wifi.resume(); self.active = "wifi"
                    return
                self.usb, self.active, self.usb_reason = snd, "usb", "ok"
                self._log("controls on USB (endpoint 0x%02x)" % snd.ep.bEndpointAddress)
            return  # nothing is sent while switching (a few ms)
        if now >= self.next_try:
            snd = self._try_usb(now)
            if snd is not None:
                self.pending_usb = snd
                self.wifi.pause()
                return
        if self.mode == "auto":
            if self.active != "wifi":
                self.active = "wifi"
                if self.wifi.paused: self.wifi.resume()
            self.wifi.update(desired)

    display = 0   # usbin.DISPLAY_*; applied to whichever USB sender is live

    def set_display(self, value):
        self.display = value
        if self.usb is not None: self.usb.set_display(value)

    def stop(self):
        if self.pending_usb is not None:
            self.pending_usb.close_device(); self.pending_usb = None
        if self.usb is not None:
            try: self.usb.stop()   # sends NEUTRAL
            except Exception: pass
            self.usb = None

    def hud_line(self):
        """(text, colour) for the overlay's controls line."""
        if self.active == "usb" and self.usb is not None:
            med, mx, rate = self.usb.write_stats()
            t = "USB OK  WRITE %s" % (("%.1f/%.1f MS (MED/MAX 5S)  %.0f SENDS/S" % (med, mx, rate)) if med is not None else "-- MS")
            return t, (120, 255, 120)
        if self.mode == "usb":
            return "USB WAITING - %s" % self.describe().split(" - ")[-1], (255, 140, 100)
        return None, None

    def describe(self):
        why = {"no-device": "NO VITA USB", "stock-plugin": "STOCK PLUGIN", "no-permission": "NO PERMISSION - UDEV RULE",
               "no-pyusb": "PYUSB MISSING", "no-libusb": "LIBUSB MISSING", "busy": "USB BUSY", "lost": "USB LOST",
               "error": "USB ERROR", "checking": "CHECKING", "off": "OFF", "ok": "OK"}.get(self.usb_reason, self.usb_reason.upper())
        if self.mode == "wifi": return "CONTROLS WIFI (CONF)"
        if self.active == "usb": return "CONTROLS %s -> USB" % self.mode.upper()
        if self.mode == "usb": return "CONTROLS USB ONLY - %s" % why
        return "CONTROLS AUTO -> WIFI  (USB: %s)" % why


class FileLog:
    """--log: one line per command sent (time, ack ms, command, Vita's reply) and every pad
    button change, in ~/VitaLink/vitalink.log. Rotates to vitalink.log.1 at 5 MB."""
    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()
        self.f = open(path, "a", buffering=1)
        self("=== Vita Link %s started (pid %d) ===" % (VERSION, os.getpid()))
    def __call__(self, msg):
        t = time.time()
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)) + ".%03d" % int((t % 1) * 1000)
        with self.lock:
            try:
                self.f.write("%s %s\n" % (stamp, msg))
                if self.f.tell() > 5 * 1024 * 1024:
                    self.f.close(); os.replace(self.path, self.path + ".1"); self.f = open(self.path, "a", buffering=1)
            except (OSError, ValueError):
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
# Deck/pad control names used in vitalink.conf (MAP_<NAME>=...). These are the *SDL* buttons the
# app sees, i.e. AFTER Steam Input: remap in Steam and the app follows automatically.
PAD_NAMES = {
    "A": sdl2.SDL_CONTROLLER_BUTTON_A, "B": sdl2.SDL_CONTROLLER_BUTTON_B, "X": sdl2.SDL_CONTROLLER_BUTTON_X,
    "Y": sdl2.SDL_CONTROLLER_BUTTON_Y, "LB": sdl2.SDL_CONTROLLER_BUTTON_LEFTSHOULDER,
    "RB": sdl2.SDL_CONTROLLER_BUTTON_RIGHTSHOULDER, "L3": sdl2.SDL_CONTROLLER_BUTTON_LEFTSTICK,
    "R3": sdl2.SDL_CONTROLLER_BUTTON_RIGHTSTICK, "START": sdl2.SDL_CONTROLLER_BUTTON_START,
    "DPAD_UP": sdl2.SDL_CONTROLLER_BUTTON_DPAD_UP, "DPAD_DOWN": sdl2.SDL_CONTROLLER_BUTTON_DPAD_DOWN,
    "DPAD_LEFT": sdl2.SDL_CONTROLLER_BUTTON_DPAD_LEFT, "DPAD_RIGHT": sdl2.SDL_CONTROLLER_BUTTON_DPAD_RIGHT,
    "PADDLE1": sdl2.SDL_CONTROLLER_BUTTON_PADDLE1, "PADDLE2": sdl2.SDL_CONTROLLER_BUTTON_PADDLE2,
    "PADDLE3": sdl2.SDL_CONTROLLER_BUTTON_PADDLE3, "PADDLE4": sdl2.SDL_CONTROLLER_BUTTON_PADDLE4,
    "LT": "TRIGGERLEFT", "RT": "TRIGGERRIGHT",  # analog triggers, "pressed" past TRIGGER_THRESHOLD
}
TRIGGER_THRESHOLD = 16000  # of 32767 (about half pull)
# Vita targets. Buttons are vitacompanion names. IMPORTANT (v0.2 finding): the Vita's real L/R
# shoulder buttons are the L1/R1 bits when injected through kernel button emulation; vitacompanion's
# "l"/"r" are the 0x100/0x200 bits (L2/R2 on a PS TV), which ordinary Vita games ignore.
VITA_BUTTONS = {"cross", "circle", "square", "triangle", "up", "down", "left", "right", "start", "select",
                "ps", "l1", "r1", "l", "r", "l2", "r2", "l3", "r3"}
REAR_ZONES = {"rear-ul": (0, 480, 272), "rear-ur": (1, 1440, 272), "rear-ll": (2, 480, 816), "rear-lr": (3, 1440, 816)}
# v0.5: rear-lr has its own slot (0.4.x put rear-ll and rear-lr both on slot 2, so holding L3+R3 sent only one)
FRONT_SLOT = 2  # mapped front-screen taps use touch slot 2 (fingers then get slots 0-1)
PROFILES = {
    # default: Vita L/R on the Deck bumpers, rear touch on the triggers and stick clicks (PS TV style)
    "default": {"A": "cross", "B": "circle", "X": "square", "Y": "triangle", "LB": "l1", "RB": "r1",
                "LT": "rear-ul", "RT": "rear-ur", "L3": "rear-ll", "R3": "rear-lr", "START": "start",
                "DPAD_UP": "up", "DPAD_DOWN": "down", "DPAD_LEFT": "left", "DPAD_RIGHT": "right",
                "PADDLE1": "ps"},
    # shooter: fire/aim on the triggers (CoD Declassified, Killzone, Resistance, Uncharted...),
    # rear touch on the bumpers (CoD: hold breath)
    "shooter": {"LT": "l1", "RT": "r1", "LB": "rear-ul", "RB": "rear-ur"},
    # classic: exactly what v0.1 sent (L/R as vitacompanion "l"/"r"), for comparison tests
    "classic": {"LB": "l", "RB": "r"},
}

def parse_target(spec):
    """'r1' / 'l1+l' / 'rear-ul' / 'front:960,544' / 'none' -> list of ('btn', name) / ('touch', key, (x, y))."""
    out = []
    for tok in spec.replace("+", " ").split():
        tok = tok.lower()
        if tok in ("none", "-", "off"):
            continue
        if tok in VITA_BUTTONS:
            out.append(("btn", tok))
        elif tok in REAR_ZONES:
            slot, x, y = REAR_ZONES[tok]; out.append(("touch", "touch:rear-touch %d" % slot, (x, y)))
        elif tok.startswith("front:"):
            x, y = (int(v) for v in tok[6:].split(","))
            out.append(("touch", "touch:front-touch %d" % FRONT_SLOT, (min(TOUCH_W - 1, x), min(TOUCH_H - 1, y))))
        else:
            raise ValueError("unknown Vita target %r" % tok)
    return out

def read_conf(path):
    """Reads simple KEY=VALUE lines from vitalink.conf (the same file the launcher sources)."""
    conf = {}
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                try: v = " ".join(shlex.split(v, comments=True))
                except ValueError: v = v.strip().strip('"\'')
                conf[k.strip()] = v
    except OSError:
        pass
    return conf

def merged_spec(conf, profile=None):
    """PROFILE preset, then MAP_<NAME> lines on top -> (profile name, {deck control: 'tok+tok'}, problems)."""
    profile = (profile or conf.get("PROFILE") or "default").lower()
    problems = []
    if profile not in PROFILES:
        problems.append("unknown PROFILE %r, using default" % profile); profile = "default"
    spec = dict(PROFILES["default"]); spec.update(PROFILES[profile])
    for k, v in conf.items():
        if k.startswith("MAP_"):
            name = k[4:].upper()
            if name not in PAD_NAMES:
                problems.append("unknown control %s" % k); continue
            spec[name] = v
    return profile, spec, problems

def build_mapping(conf, profile=None, spec=None):
    """Profile first, then any MAP_<NAME> lines on top. Returns (profile, {name: targets}, problems).
    v0.5: spec= (from a visual-mapper profile) replaces PROFILE/MAP_* entirely."""
    if spec is None:
        profile, spec, problems = merged_spec(conf, profile)
    else:
        problems = []
    mapping = {}
    for name, v in spec.items():
        try: mapping[name] = parse_target(v)
        except ValueError as e:
            problems.append("%s: %s, kept %s" % (name, e, PROFILES["default"].get(name, "none")))
            mapping[name] = parse_target(PROFILES["default"].get(name, "none"))
    return profile, mapping, problems

def load_visual_mapping(conf, base_dir=None, name=None):
    """v0.5: the visual mapper's saved profile, if one is active. Returns (vmap.Profile or None, problems)."""
    base_dir = base_dir or HERE
    name = name or vmap.active_name(base_dir, conf)
    if not name:
        return None, []
    path = vmap.mapping_path(base_dir, name)
    try:
        prof = vmap.load_profile_file(path)
    except (OSError, vmap.MappingError) as e:
        return None, ["mapping %s not used (%s); using PROFILE/MAP_* settings" % (name, e)]
    return prof, list(getattr(prof, "load_problems", []))

def profile_for_editing(conf, profile=None):
    """What the mapper opens with when no visual mapping exists yet: today's PROFILE + MAP_* as a profile."""
    pname, spec, _ = merged_spec(conf, profile)
    return vmap.Profile.from_spec(spec, name="my-controls", based_on=pname)

KEYMAP = {  # PC keyboard -> Vita button
    sdl2.SDLK_UP: "up", sdl2.SDLK_DOWN: "down", sdl2.SDLK_LEFT: "left", sdl2.SDLK_RIGHT: "right",
    sdl2.SDLK_z: "cross", sdl2.SDLK_x: "circle", sdl2.SDLK_c: "square", sdl2.SDLK_v: "triangle",
    sdl2.SDLK_q: "l1", sdl2.SDLK_e: "r1", sdl2.SDLK_RETURN: "start", sdl2.SDLK_BACKSPACE: "select", sdl2.SDLK_h: "ps",
}
STICK_KEYS = {"left-stick": (sdl2.SDLK_a, sdl2.SDLK_d, sdl2.SDLK_w, sdl2.SDLK_s),
              "right-stick": (sdl2.SDLK_j, sdl2.SDLK_l, sdl2.SDLK_i, sdl2.SDLK_k)}
MIN_HOLD = 0.06  # every tap is held at least 60 ms so the Vita's input polling sees it
MOUSE_STICK_HOLD = 0.05  # MOUSE=right-stick: the stick recentres this long after the mouse stops

def mouse_to_stick(dx, dy, gain):
    """MOUSE=right-stick: one motion event (pixels) -> Vita right stick (0..255). gain = full tilt per pixel/event."""
    fx = max(-1.0, min(1.0, dx * gain)); fy = max(-1.0, min(1.0, dy * gain))
    if fx == 0 and fy == 0: return None
    to = lambda v: max(0, min(255, int(round(128 + v * 127.5))))
    return (to(fx), to(fy))

# v0.5: SDL 2.x's HIDAPI Steam Deck driver reports the stick Y axes as -raw (SDL_hidapi_steamdeck.c:
# "-pInReport->payload.deckState.sLeftStickY"). The raw value is a signed 16-bit number, so a stick
# pushed all the way DOWN (raw -32768) becomes +32768, which does not fit in SDL's Sint16 and wraps
# to -32768: full UP. Up is unaffected (raw +32767 -> -32767), so -32768 on a Deck Y axis can only
# mean "full down" - BUT only when SDL really reads the Deck through HIDAPI (/dev/hidraw*).
# v0.5.1b: in Game Mode Steam gives games a *virtual* pad (evdev, /dev/input/event*) that SDL renames
# "Steam Deck Controller" 28de:1205 from Steam's SteamVirtualGamepadInfo; there -32768 is a real full
# UP. 0.5.1 unwrapped that too, so full up was sent as full down (reported as "up looks held").
STEAM_DECK_PADS = {(0x28DE, 0x1205)}   # Valve, Steam Deck built-in controller (HIDAPI driver)

def deck_y_unwrap(value):
    """A Steam Deck stick Y value from SDL -> the value it should have been (-32768 = wrapped full down)."""
    return 32767 if value == -32768 else value

def pad_wraps_y(pad):
    """True only for the Deck's own controller read by SDL's HIDAPI driver (device path /dev/hidraw*).
    Steam's virtual gamepad carries the same name and ids in Game Mode but is evdev: never unwrapped."""
    if not pad: return False
    try:
        if (sdl2.SDL_GameControllerGetVendor(pad), sdl2.SDL_GameControllerGetProduct(pad)) not in STEAM_DECK_PADS:
            return False
        path = sdl2.SDL_GameControllerPath(pad) if hasattr(sdl2, "SDL_GameControllerPath") else None
        if isinstance(path, bytes): path = path.decode(errors="replace")
        return bool(path) and path.startswith("/dev/hidraw")
    except Exception:
        return False

def pad_describe(pad):
    """'name 28de:1205 /dev/...' for the log and the trace."""
    if not pad: return "none"
    try:
        name = (sdl2.SDL_GameControllerName(pad) or b"?").decode(errors="replace")
        path = sdl2.SDL_GameControllerPath(pad) if hasattr(sdl2, "SDL_GameControllerPath") else None
        if isinstance(path, bytes): path = path.decode(errors="replace")
        return "%s %04x:%04x %s" % (name, sdl2.SDL_GameControllerGetVendor(pad), sdl2.SDL_GameControllerGetProduct(pad), path or "?")
    except Exception:
        return "?"

Y_AXES = (sdl2.SDL_CONTROLLER_AXIS_LEFTY, sdl2.SDL_CONTROLLER_AXIS_RIGHTY)

class AxisReader:
    """Reads controller axes; on a wrapping (HIDAPI Deck) pad, -32768 on a Y axis counts as full down only
    when the stick was already on the down side (last value >= 0). Coming from the up side it stays up,
    and nothing latches: every read is decided from the previous real reading."""
    def __init__(self):
        self.last = {}
    def __call__(self, pad, axis, wraps):
        v = sdl2.SDL_GameControllerGetAxis(pad, axis)
        if wraps and axis in Y_AXES and v == -32768 and self.last.get(axis, 0) >= 0:
            v = 32767
        self.last[axis] = v
        return v

def read_axis(pad, axis, wraps, reader=None):
    if reader is not None: return reader(pad, axis, wraps)
    v = sdl2.SDL_GameControllerGetAxis(pad, axis)
    return deck_y_unwrap(v) if wraps and axis in Y_AXES else v

def stick_value(x, y, deadzone, anti_deadzone=0.0, outer=1.0):
    """SDL axes (-32768..32767) -> Vita (0..255, 128 centre) or None inside the deadzone.

    Scaled radial deadzone: output 0 at the deadzone edge, full at `outer` (1.0 = the edge of the
    Deck stick's travel). anti_deadzone (0-0.9) makes the output start at that fraction instead of 0,
    for games with their own big inner deadzone (the two deadzones otherwise add up).
    Defaults (anti 0, outer 1) give exactly the 0.4.x values."""
    fx, fy = max(-1.0, x / 32767.0), max(-1.0, y / 32767.0)
    mag = (fx * fx + fy * fy) ** 0.5
    if mag < deadzone or mag == 0:
        return None
    outer = max(deadzone + 0.01, min(1.0, outer))
    t = min(1.0, (mag - deadzone) / (outer - deadzone))
    if anti_deadzone > 0:
        t = anti_deadzone + (1.0 - anti_deadzone) * t
    k = t / mag
    to = lambda v: max(0, min(255, int(round(128 + v * k * 127.5))))
    return (to(fx), to(fy))

def parse_stick_cap(text):
    """STICK_RANGE_CAP=lo-hi (e.g. 2-253) -> (lo, hi), or None when off/empty/invalid.
    Clamps every sent stick byte into lo..hi (test for games that treat the extreme 0/255 oddly)."""
    t = (text or "").strip().lower()
    if t in ("", "0", "off", "no", "false"):
        return None
    try:
        lo, hi = (int(v) for v in t.replace(" ", "").split("-"))
    except ValueError:
        return None
    if not (0 <= lo < 128 < hi <= 255):
        return None
    return (lo, hi)

def cap_stick(v, cap):
    """Clamp a sent (x, y) into the STICK_RANGE_CAP range; None (deadzone) and cap None pass through."""
    if not v or not cap:
        return v
    lo, hi = cap
    return (max(lo, min(hi, v[0])), max(lo, min(hi, v[1])))

# ----------------------------------------------------------------------------- vita screen
def vita_command(host, port, line, timeout=1.5):
    """One vitacompanion command on its own short TCP connection (the server serves one request per
    connection, so this never disturbs the Wi-Fi controls link). Returns the reply text."""
    s = socket.create_connection((host, port), timeout=timeout)
    try:
        s.sendall((line.strip() + "\n").encode())
        try: s.shutdown(socket.SHUT_WR)
        except OSError: pass
        s.settimeout(timeout); reply = b""
        while True:
            d = s.recv(4096)
            if not d: break
            reply += d
        return reply.decode(errors="replace").strip()
    finally:
        s.close()


class VitaScreen:
    """v0.4.4: the Vita's panel backlight, switched by the vitastream-vitalink plugin itself (USB packet
    byte 19, plugin bcdDevice >= 0x0101). Same SceOled/SceLcd path as vitastream.cfg screen=off: no
    power-manager display-off, so no lock screen and no sleep. The plugin turns the panel back on by
    itself when streaming stops, the cable is pulled, or our packets stop for 1 s (app quit/crash).
    (v0.4.3 used vitacompanion 'screen off', which brought up the lock screen: never again.)"""

    def __init__(self, controls, mode, logger=None):
        self.controls, self.mode, self.logger = controls, mode, logger
        self.want_off = False
        self.touched = False         # nothing sent until auto (first frame) or the hotkey decides
        self.last_state = None

    def set_off(self, off):
        self.want_off = off; self.touched = True

    def toggle(self):
        self.set_off(not self.want_off); return self.want_off

    def supported(self):
        u = self.controls.usb
        return self.controls.active == "usb" and u is not None and u.supports_display

    def tick(self, now):
        value = (usbin.DISPLAY_OFF if self.want_off else usbin.DISPLAY_ON) if self.touched else usbin.DISPLAY_DEFAULT
        self.controls.set_display(value)
        state = (value, self.supported())
        if state != self.last_state and self.logger:
            self.logger("vita screen request %s (%s)" % ({0: "default", 1: "on", 2: "off"}[value],
                        "plugin applies it" if state[1] else "needs USB controls + plugin 0x0101"))
        self.last_state = state

    def close(self):
        self.want_off = False
        try: self.controls.set_display(usbin.DISPLAY_DEFAULT)
        except Exception: pass

    def hud(self):
        if not self.supported():
            u = self.controls.usb
            why = "UPDATE VITA PLUGIN" if (self.controls.active == "usb" and u is not None) else "NEEDS USB CONTROLS"
            return "VITA SCREEN %s - %s" % ("OFF REQUESTED" if self.want_off else "ON", why)
        return "VITA SCREEN %s  (VITA_SCREEN=%s)  SELECT+DOWN" % ("OFF" if self.want_off else "ON", self.mode.upper())


# ----------------------------------------------------------------------------- app
class App:
    def __init__(self, a):
        self.a = a
        self.logger = FileLog(a.log_file) if a.log else None
        self.visual, vproblems = (None, []) if a.profile else load_visual_mapping(a.conf, name=a.mapping)
        self.options = {"touchscreen": a.touchscreen, "mouse": a.mouse}
        self.apply_profile(self.visual, log=False)
        problems = self.map_problems_base + vproblems
        self.link = VitaLink(a.host, a.port, dry_run=a.dry_run, stick_hz=a.stick_hz, stick_step=a.stick_step,
                             logger=self.logger)
        self.controls = Controls(a.controls, self.link, logger=self.logger)
        self.screen = VitaScreen(self.controls, a.vita_screen, logger=self.logger)
        try: os.remove(os.path.join(HERE, OLD_SCREEN_MARK_FILE))
        except OSError: pass
        self.screen_auto_done = a.vita_screen == "on"   # auto/off: panel off once the first video frame shows
        self.map_problems = problems
        for p in problems: print("vitalink.conf:", p, flush=True)
        self.mapper = None
        self.mouse_stick, self.mouse_stick_t = None, 0.0
        if self.logger:
            self.logger("profile %s, stick %d Hz step %d, deadzone %.2f%s" % (self.profile, a.stick_hz, a.stick_step,
                        a.deadzone, ", WIFI SAVER" if a.wifi_saver else ""))
            for name in sorted(self.mapping):
                self.logger("map %s -> %s" % (name, " + ".join(t[1] if t[0] == "btn" else "%s@%d,%d" % (t[1][6:], t[2][0], t[2][1]) for t in self.mapping[name]) or "none"))
        self.cap, self.cap_err, self.next_cap_try = None, "", 0.0
        self.overlay = True; self.overlay_until = time.monotonic() + 6
        self.smooth = a.smooth
        self.fullscreen = a.fullscreen
        self.keys = set(); self.tap_until = {}
        self.fingers = {}; self.mouse_front = None; self.mouse_rear = None
        self.pad = None
        self.sel_down_t = None; self.sel_combo = False; self.sel_tap_until = 0.0
        self.prev_pad = {}
        self.prev_named = {}
        self.exit_hold_t = None
        self.running = True
        # v0.5.3 Mirror mode: a detached worker owns the Vita's USB while it runs (see vitalink_mirror_mode)
        self.mirror = MirrorWorker(HERE, log=(self.logger or (lambda m: print(m, flush=True))),
                                   source=getattr(a, "mirror_source", "pipewire"))
        self.mirror_on = False          # True while the worker runs and this app keeps its hands off USB
        self.mirror_exit_at = None      # window closes back to Steam at this time after Mirror starts
        self.mirror_next_check = 0.0
        self.mirror_wait_until = None   # set while waiting for the worker to report running
        self.fps, self.frames, self.fps_t, self.age_ms = 0.0, 0, time.monotonic(), None
        self.iv_last, self.iv_win, self.iv_text = None, [], ""
        self.toast, self.toast_until, self.tex, self.tex_size = "", 0.0, None, None
        self.have_frame = False
        self.last_mouse_move = 0.0
        self.test_events = []
        # v0.5.3 frame generation (run-lsfg.sh): present only on new video / UI change, fixed control tick
        self.paced = lsfg_paced_from_env()
        self.lsfg_debug = bool((os.environ.get("VITALINK_LSFG_DEBUG") or "").strip() not in ("", "0"))
        self.pacer = PresentPacer()
        self.new_frame = False
        self.last_frame_t = 0.0
        self.tex_creates = self.ren_creates = self.overlay_toggles = 0
        self.trackpad = {}
        self.doctor = None   # Select + D-pad Right / F7: the doctor's short report, or None
        self._wrap_key, self._wrap_val = None, False
        self.axis_reader = AxisReader()
        self.last_raw = (0, 0, 0, 0)
        self.input_line = ""
        trace_path = getattr(a, "trace_file", None) or os.path.join(HERE, "vitalink-input-trace.log")
        self.trace = FileLog(trace_path) if getattr(a, "trace_input", False) else None
        self.trace_last = None
        if self.trace: print("input trace: %s" % trace_path, flush=True)

    # -- mapping (v0.5)
    def apply_profile(self, prof, log=True):
        """Use a visual-mapper profile (or None = PROFILE/MAP_* from vitalink.conf). Takes effect next frame."""
        a = self.a
        if prof is None:
            self.profile, self.mapping, self.map_problems_base = build_mapping(a.conf, a.profile)
            self.stick_src = {"left-stick": "LEFT_STICK", "right-stick": "RIGHT_STICK"}
            self.key_bind = {}
        else:
            _, self.mapping, self.map_problems_base = build_mapping(a.conf, spec=prof.to_spec())
            self.profile = prof.name
            self.stick_src = prof.stick_sources()
            self.key_bind = {}
            for kname, toks in prof.key_bindings().items():
                code = sdl2.SDL_GetKeyFromName(kname.encode())
                if code == sdl2.SDLK_UNKNOWN: continue
                try: self.key_bind[code] = parse_target("+".join(toks))
                except ValueError: pass
            for k, v in prof.options.items():
                self.options[k] = v
        self.visual = prof
        if log and self.logger: self.logger("mapping now %s" % self.profile)

    def open_mapper(self, now):
        import vitalink_mapper
        prof = self.visual.copy() if self.visual else profile_for_editing(self.a.conf, self.a.profile)
        prof.options.setdefault("touchscreen", self.options["touchscreen"])
        ed = vmap.Editor(prof)
        def save(p):
            path = vmap.save_profile(HERE, p)
            self.apply_profile(p.copy())
            return path
        def close():
            if self.mapper: self.mapper.text.close()
            self.mapper = None
            self.prev_pad = {b: True for b in list(PAD_NAMES.values()) if not isinstance(b, str)}  # no stray presses
        ctx = {"get_pad": lambda: self.pad, "stick_value": lambda x, y: cap_stick(stick_value(x, y, self.a.deadzone, self.a.anti_deadzone, self.a.stick_outer), getattr(self.a, "stick_cap", None)),
               "save": save, "close": close, "read_axis": lambda pad, ax: read_axis(pad, ax, self.pad_wraps(), self.axis_reader),
               "stick_params": lambda: (self.a.deadzone, self.a.anti_deadzone, self.a.stick_outer), "stick_cap": lambda: getattr(self.a, "stick_cap", None), "video_tex": lambda: self.tex if self.have_frame else None,
               "fallback_draw": draw_text, "quit": lambda: setattr(self, "running", False)}
        self.mapper = vitalink_mapper.Mapper(self.ren, ed, ctx)
        self.sel_combo = True
        if self.logger: self.logger("mapper opened")

    def toggle_touchscreen(self, now):
        self.options["touchscreen"] = "rear" if self.options["touchscreen"] == "front" else "front"
        self.fingers.clear()
        self.toast = "DECK TOUCHSCREEN -> VITA %s TOUCH" % self.options["touchscreen"].upper(); self.toast_until = now + 2.5

    # -- doctor (v0.5): "why isn't it working?"
    def open_doctor(self, now):
        """Select + D-pad Right / F7. Runs the probes once and shows the short report; a second
        press closes it. `--doctor` prints the same checks with their repair steps."""
        if self.doctor is not None:
            self.doctor = None
            return
        import vitalink_doctor
        ctx = {"version": VERSION, "controls": self.controls, "streaming": self.cap is not None,
               "fps": self.fps, "age_ms": self.age_ms, "audio_enabled": self.a.audio,
               "profile": self.profile, "map_problems": self.map_problems, "capture_error": self.cap_err}
        self.doctor = vitalink_doctor.report_lines(vitalink_doctor.run_all(ctx))
        if self.logger:
            for text, _status in self.doctor:
                self.logger("doctor %s" % text)

    def draw_doctor(self, w, h):
        lines = self.doctor or []
        if not lines:
            return
        s = 2 if len(lines) > 14 else 3
        lh = 8 * s
        bw = min(w - 20, max(len(t) for t, _ in lines) * 4 * s + 24)
        bh = min(h - 20, len(lines) * lh + 16)
        sdl2.SDL_SetRenderDrawBlendMode(self.ren, sdl2.SDL_BLENDMODE_BLEND)
        sdl2.SDL_SetRenderDrawColor(self.ren, 0, 0, 0, 235)
        sdl2.SDL_RenderFillRect(self.ren, sdl2.SDL_Rect(10, 10, bw, bh))
        colours = {"ok": (120, 255, 120), "warn": (255, 220, 90), "fail": (255, 140, 100), "skip": (200, 200, 200)}
        for i, (text, status) in enumerate(lines):
            if 18 + (i + 1) * lh > bh + 10:
                break
            draw_text(self.ren, 22, 18 + i * lh, text, s, colours.get(status, (255, 255, 255)))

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
            self.cap = VitaCapture(dev, w=self.a.capture[0], h=self.a.capture[1], fps=self.a.fps); self.cap_err = ""
            self.iv_last = None; self.iv_win = []
            if self.tex_size != tuple(self.a.capture): self.ensure_texture()
        except Exception as e:
            self.cap = None; self.cap_err = ("VIDEO ERROR: %s" % e)[:60]

    def pump_video(self):
        """True when a new video frame was taken this call."""
        if not self.cap:
            return False
        try:
            got = self.cap.latest()
        except OSError as e:  # unplugged
            self.cap.close(); self.cap = None; self.have_frame = False; self.cap_err = "VIDEO LOST (%s)" % e.strerror
            if self.a.vita_screen != "on":   # Vita unplugged (the plugin already relit it): off again when video is back
                if self.screen.want_off: self.screen.set_off(False)
                self.screen_auto_done = False
            return False
        if got:
            idx, ts = got
            sdl2.SDL_UpdateTexture(self.tex, None, ctypes.c_void_p(self.cap.ptr(idx)), self.cap.pitch)
            self.cap.requeue(idx)
            self.have_frame = True
            if not self.screen_auto_done:
                self.screen_auto_done = True; self.screen.set_off(True)
                if self.screen.supported(): self.toast, self.toast_until = "VITA SCREEN OFF  (SELECT+DOWN = ON)", time.monotonic() + 3
            self.frames += 1
            for t in self.cap.stamps:
                if t > 0 and self.iv_last is not None:
                    self.iv_win.append((t - self.iv_last) * 1000)
                if t > 0: self.iv_last = t
            del self.cap.stamps[:]
            if len(self.iv_win) > 300: del self.iv_win[:-300]
            self.age_ms = (time.clock_gettime(time.CLOCK_MONOTONIC) - ts) * 1000 if ts > 0 else None
            return True
        return False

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
        self.overlay_toggles += 1   # only a flag: no texture, renderer or window call (frame generation hates swapchain churn)

    def toggle_vita_screen(self, now):
        off = self.screen.toggle()
        self.toast = "VITA SCREEN OFF" if off else "VITA SCREEN ON"
        if not self.screen.supported(): self.toast += " (NEEDS USB CONTROLS + NEW PLUGIN)"
        self.toast_until = now + 2.5

    def cycle_video_mode(self, now):
        """Select+B: FULL -> SMOOTH -> 30 FPS -> FULL. Reopens the USB video stream (about half a second)."""
        cur = video_mode_name(self.a.capture, self.a.fps)
        names = [m[0] for m in VIDEO_MODES]
        name, size, fps = VIDEO_MODES[(names.index(cur) + 1) % len(VIDEO_MODES) if cur in names else 0]
        self.a.capture, self.a.fps = size, fps
        if self.cap:
            try: self.cap.close()
            except Exception: pass
            self.cap = None
        self.next_cap_try = 0.0          # reopen right away; the last picture stays up meanwhile
        self.iv_last, self.iv_win, self.iv_text = None, [], ""
        self.toast, self.toast_until = "VIDEO %s  %dX%d %d FPS" % (name, size[0], size[1], fps), now + 2.5
        if self.logger: self.logger("video mode %s %dx%d %d fps" % (name, size[0], size[1], fps))
        if self.a.video_remember:
            try:
                with open(os.path.join(HERE, VIDEO_MODE_FILE), "w") as f: f.write("%dx%d %d\n" % (size[0], size[1], fps))
            except OSError:
                pass

    def ensure_texture(self):
        w, h = self.a.capture
        if self.tex_size == (w, h): return
        new = sdl2.SDL_CreateTexture(self.ren, sdl2.SDL_PIXELFORMAT_NV12, sdl2.SDL_TEXTUREACCESS_STREAMING, w, h)
        if not new: return
        if self.tex: sdl2.SDL_DestroyTexture(self.tex)
        self.tex, self.tex_size = new, (w, h)
        self.tex_creates += 1
        sdl2.SDL_SetTextureScaleMode(self.tex, sdl2.SDL_ScaleModeLinear if self.smooth else sdl2.SDL_ScaleModeNearest)
        self.have_frame = False

    def toggle_smooth(self):
        self.smooth = not self.smooth
        sdl2.SDL_SetTextureScaleMode(self.tex, sdl2.SDL_ScaleModeLinear if self.smooth else sdl2.SDL_ScaleModeNearest)

    def handle_event(self, e, now):
        t = e.type
        if t == sdl2.SDL_QUIT:
            self.running = False
        elif self.mapper is not None:
            if t == sdl2.SDL_CONTROLLERDEVICEADDED and self.pad is None: self.pad = sdl2.SDL_GameControllerOpen(e.cdevice.which)
            elif t == sdl2.SDL_CONTROLLERDEVICEREMOVED and self.pad is not None:
                sdl2.SDL_GameControllerClose(self.pad); self.pad = None; self.open_first_pad()
            else: self.mapper.handle_event(e)
        elif t == sdl2.SDL_KEYDOWN and not e.key.repeat:
            k = e.key.keysym.sym
            # Escape does not quit. In Steam Deck Desktop Mode the desktop layout turns the
            # B button into the Escape key, and quitting here closed the app on an early build.
            # The old guard (ignore Escape only while a gamepad is open) missed the case where
            # Steam never hands the app a gamepad and only sends the key. Close the window, or
            # hold View + Start for 1.5 s.
            if k in (sdl2.SDLK_F11, sdl2.SDLK_f): self.set_fullscreen(not self.fullscreen)
            elif k == sdl2.SDLK_F1: self.toggle_overlay()
            elif k == sdl2.SDLK_F2: self.toggle_smooth()
            elif k == sdl2.SDLK_F3: self.cycle_video_mode(time.monotonic())
            elif k == sdl2.SDLK_F4: self.toggle_vita_screen(time.monotonic())
            elif k == sdl2.SDLK_F5: self.open_mapper(now)
            elif k == sdl2.SDLK_F6: self.toggle_touchscreen(now)
            elif k == sdl2.SDLK_F7: self.open_doctor(now)
            elif k == sdl2.SDLK_F9: self.toggle_mirror(now)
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
            if self.options.get("mouse") == "right-stick":
                self.mouse_stick = mouse_to_stick(e.motion.xrel, e.motion.yrel, self.a.mouse_gain); self.mouse_stick_t = now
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
        touch_map = {}
        if self.pad:
            gb = lambda b: sdl2.SDL_GameControllerGetButton(self.pad, b) == 1
            wraps = self.pad_wraps()
            ga = lambda ax: read_axis(self.pad, ax, wraps, self.axis_reader)
            sel = gb(sdl2.SDL_CONTROLLER_BUTTON_BACK)
            edge = lambda b: gb(b) and not self.prev_pad.get(b)
            combo_btns = (sdl2.SDL_CONTROLLER_BUTTON_X, sdl2.SDL_CONTROLLER_BUTTON_Y, sdl2.SDL_CONTROLLER_BUTTON_A, sdl2.SDL_CONTROLLER_BUTTON_B, sdl2.SDL_CONTROLLER_BUTTON_START)
            if sel:
                if self.sel_down_t is None: self.sel_down_t, self.sel_combo = now, False
                if edge(sdl2.SDL_CONTROLLER_BUTTON_Y): self.toggle_overlay(); self.sel_combo = True
                if edge(sdl2.SDL_CONTROLLER_BUTTON_X): self.tap("ps", now); self.sel_combo = True
                if edge(sdl2.SDL_CONTROLLER_BUTTON_A): self.toggle_smooth(); self.sel_combo = True
                if edge(sdl2.SDL_CONTROLLER_BUTTON_B): self.cycle_video_mode(now); self.sel_combo = True
                if edge(sdl2.SDL_CONTROLLER_BUTTON_DPAD_DOWN): self.toggle_vita_screen(now); self.sel_combo = True
                if edge(sdl2.SDL_CONTROLLER_BUTTON_DPAD_UP): self.open_mapper(now); self.sel_combo = True; return {}
                if edge(sdl2.SDL_CONTROLLER_BUTTON_DPAD_LEFT): self.toggle_touchscreen(now); self.sel_combo = True
                if edge(sdl2.SDL_CONTROLLER_BUTTON_DPAD_RIGHT): self.open_doctor(now); self.sel_combo = True
                if edge(sdl2.SDL_CONTROLLER_BUTTON_RIGHTSHOULDER): self.toggle_mirror(now); self.sel_combo = True
                if gb(sdl2.SDL_CONTROLLER_BUTTON_START):
                    self.sel_combo = True
                    self.exit_hold_t = self.exit_hold_t or now
                    if now - self.exit_hold_t > 1.5: self.running = False
                else:
                    self.exit_hold_t = None
            else:
                if self.sel_down_t is not None and not self.sel_combo: self.tap("select", now)
                self.sel_down_t, self.exit_hold_t = None, None
            combo_names = ("X", "Y", "A", "B", "START", "DPAD_DOWN", "DPAD_UP", "DPAD_LEFT", "DPAD_RIGHT", "RB")
            for name, targets in self.mapping.items():
                src = PAD_NAMES[name]
                if isinstance(src, str):
                    on = ga(getattr(sdl2, "SDL_CONTROLLER_AXIS_" + src)) > TRIGGER_THRESHOLD
                else:
                    on = gb(src)
                    if sel and name in combo_names:
                        on = False
                if self.logger and on != self.prev_named.get(name, False):
                    self.logger("pad %s %s" % (name, "down" if on else "up"))
                self.prev_named[name] = on
                if not on:
                    continue
                for t in targets:
                    if t[0] == "btn": btn(t[1])
                    else: touch_map[t[1]] = t[2]
            for b in [x for x in PAD_NAMES.values() if not isinstance(x, str)] + [sdl2.SDL_CONTROLLER_BUTTON_BACK]:
                self.prev_pad[b] = gb(b)
            axes = {"LEFT_STICK": (sdl2.SDL_CONTROLLER_AXIS_LEFTX, sdl2.SDL_CONTROLLER_AXIS_LEFTY),
                    "RIGHT_STICK": (sdl2.SDL_CONTROLLER_AXIS_RIGHTX, sdl2.SDL_CONTROLLER_AXIS_RIGHTY)}
            self.last_raw = (ga(sdl2.SDL_CONTROLLER_AXIS_LEFTX), ga(sdl2.SDL_CONTROLLER_AXIS_LEFTY),
                             ga(sdl2.SDL_CONTROLLER_AXIS_RIGHTX), ga(sdl2.SDL_CONTROLLER_AXIS_RIGHTY))
            for stick in ("left-stick", "right-stick"):
                src = self.stick_src.get(stick)
                if src not in axes: continue
                ax, ay = axes[src]
                v = stick_value(ga(ax), ga(ay), self.a.deadzone, self.a.anti_deadzone, self.a.stick_outer)
                if v: d["stick:" + stick] = v
        for code, targets in self.key_bind.items():   # v0.5 keyboard bindings from the visual mapper
            if code in self.keys:
                for t in targets:
                    if t[0] == "btn": btn(t[1])
                    else: touch_map[t[1]] = t[2]
        if self.mouse_stick and now - self.mouse_stick_t < MOUSE_STICK_HOLD:
            d["stick:right-stick"] = self.mouse_stick
        for n, until in list(self.tap_until.items()):
            if now < until: btn(n)
            else: del self.tap_until[n]
        rp = self.mouse_rear or next(iter(self.trackpad.values()), None)
        if rp: d["touch:rear-touch 3"] = rp
        slots = list(self.fingers.values())[:3]
        panel = "rear" if self.options.get("touchscreen") == "rear" else "front"   # v0.5: Select+Left / F6
        for i, pos in enumerate(slots):
            d["touch:%s-touch %d" % (panel, i)] = pos
        if self.mouse_front: d["touch:front-touch 3"] = self.mouse_front
        d.update(touch_map)  # mapped rear zones / front taps win over fingers on the same slot
        cap = getattr(self.a, "stick_cap", None)
        if cap:   # STICK_RANGE_CAP: every sent stick, whatever produced it
            for k in [k for k in d if k.startswith("stick:")]:
                d[k] = cap_stick(d[k], cap)
        self.trace_input(now, d)
        return d

    def pad_wraps(self):
        """Cached pad_wraps_y() for the open pad."""
        key = id(self.pad) if self.pad else None
        if key != self._wrap_key:
            self._wrap_key, self._wrap_val = key, pad_wraps_y(self.pad)
            self.axis_reader = AxisReader()
            msg = "pad %s, stick Y unwrap %s" % (pad_describe(self.pad), "on (HIDAPI)" if self._wrap_val else "off")
            if self.logger and self.pad: self.logger(msg)
            if self.trace is not None and self.pad: self.trace(msg)
        return self._wrap_val

    def trace_input(self, now, d):
        """v0.5: what is sent to the Vita, in words: overlay line + TRACE_INPUT=1 log (vitalink-input-trace.log)."""
        st = usbin.state_from_desired(d)
        names, seen = [], set()
        for n, bit in sorted(usbin.BUTTONS.items(), key=lambda kv: kv[1]):
            if st.buttons & bit and bit not in seen: names.append(n); seen.add(bit)
        touch = sorted(k[6:] for k in d if k.startswith("touch:"))
        fmt = lambda v: "%d,%d" % v if v else "--"
        raw = self.last_raw
        cap = getattr(self.a, "stick_cap", None)
        line = "SENT L %s R %s  BTN %s%s  RAW LY %d%s" % (fmt(st.left), fmt(st.right), " ".join(names) or "-",
                                                        ("  TOUCH " + " ".join(touch)) if touch else "", raw[1],
                                                        ("  CAP %d-%d" % cap) if cap else "")
        self.input_line = line
        if self.trace is not None:
            sig = (st.left, st.right, st.buttons, tuple(touch), raw)
            if sig != self.trace_last:
                self.trace_last = sig
                self.trace("raw L %6d %6d R %6d %6d | sent L %-7s R %-7s | btn %s | touch %s" % (
                    raw[0], raw[1], raw[2], raw[3], fmt(st.left), fmt(st.right), " ".join(names) or "-", " ".join(touch) or "-"))

    # -- drawing
    def draw_overlay(self, now):
        lk = self.link
        med, mx, rate = lk.stats()
        net = {"ok": "NET OK", "dry-run": "NET DRY-RUN", "offline": "NET OFFLINE", "reconnecting": "NET RECONNECTING",
               "connecting": "NET CONNECTING"}.get(lk.status, lk.status.upper())
        usb_text, usb_col = self.controls.hud_line()
        on_usb = usb_text is not None and self.controls.active == "usb"
        lines = ["VITA LINK %s  %s" % (VERSION, self.a.host),
                 usb_text if usb_text is not None else "%s  ACK %s" % (net, ("%.0f/%.0f MS (MED/MAX 5S)  %.0f SENDS/S" % (med, mx, rate)) if med is not None else "-- MS"),
                 self.controls.describe(),
                 ("STICK FULL RATE  PROFILE %s" % self.profile.upper()) if on_usb else
                 "STICK %d HZ%s  PROFILE %s%s" % (round(1 / lk.stick_interval), ("  BACKOFF %d" % lk.backoff_level) if lk.backoff_level else "",
                                                 self.profile.upper(), "  WIFI SAVER" if self.a.wifi_saver else ""),
                 ("VIDEO %s %dX%d %d  %.0f FPS  AGE %s MS" % (video_mode_name(self.a.capture, self.a.fps), self.a.capture[0], self.a.capture[1], self.a.fps, self.fps, "%.0f" % self.age_ms if self.age_ms is not None else "--")) if self.cap else (self.cap_err or "VIDEO OFF"),
                 self.iv_text or "GAP --",
                 "PAD %s  SCALE %s" % ("YES" if self.pad else "NONE", "SMOOTH" if self.smooth else "NEAREST"),
                 "SELECT+Y OVERLAY  SELECT+X PS  SELECT+A SCALE",
                 "SELECT+B VIDEO MODE (FULL / SMOOTH / 30 FPS)",
                 self.screen.hud(),
                 self.input_line[:64] or "SENT --",
                 "HOLD SELECT+START 1.5S = EXIT   OR CLOSE THE WINDOW"]
        if getattr(self.a, "experimental_mirror", False):
            lines.insert(lines.index("SELECT+B VIDEO MODE (FULL / SMOOTH / 30 FPS)") + 1,
                         "MODE VITA -> DECK   SELECT+R1 = MIRROR (DECK -> VITA)")
        au = getattr(self, "audio", None)
        if au: lines.append({"on": "AUDIO ON  %d MS" % au.latency, "waiting": "AUDIO WAITING FOR VITA USB AUDIO",
                             "off": "AUDIO OFF", "error": "AUDIO ERROR - SEE LOG", "starting": "AUDIO STARTING",
                             "no-output": "AUDIO: DECK HAS NO OUTPUT (DUMMY) - REBOOT DECK OR RESTART PIPEWIRE",
                             "no-data": "AUDIO: VITA SENDS NO SOUND OVER USB (VITA PLUGIN SIDE)"}.get(au.status, au.status.upper()))
        if self.a.log: lines.append("LOGGING TO VITALINK.LOG")
        if self.map_problems: lines.append(("CONF: " + self.map_problems[0])[:60])
        s = 3; lh = 8 * s
        bw = max(len(l) for l in lines) * 4 * s + 24; bh = len(lines) * lh + 16
        sdl2.SDL_SetRenderDrawBlendMode(self.ren, sdl2.SDL_BLENDMODE_BLEND)
        sdl2.SDL_SetRenderDrawColor(self.ren, 0, 0, 0, 170)
        sdl2.SDL_RenderFillRect(self.ren, sdl2.SDL_Rect(10, 10, bw, bh))
        for i, l in enumerate(lines):
            col = (255, 255, 255)
            if i == 1: col = usb_col if usb_text is not None else (120, 255, 120) if lk.status in ("ok", "dry-run") and (med or 0) < 25 else (255, 220, 90) if lk.status == "ok" and (med or 0) < 45 else (255, 140, 100)
            if i == 2 and self.controls.mode == "usb" and not on_usb: col = (255, 140, 100)
            if i == 3 and lk.backoff_level and not on_usb: col = (255, 220, 90)
            draw_text(self.ren, 22, 18 + i * lh, l, s, col)

    def draw_badge(self):
        lk = self.link
        c = self.controls
        if c.active == "usb": return
        if c.mode == "usb": msg = "VITA USB CONTROLS: " + c.usb_reason.upper()
        elif c.active == "none": return
        elif lk.status not in ("ok", "dry-run"): msg = "VITA NET " + lk.status.upper()
        elif lk.backoff_level >= 2: msg = "WIFI SLOW"
        else: return
        w = ctypes.c_int(); sdl2.SDL_GetRendererOutputSize(self.ren, ctypes.byref(w), None)
        draw_text(self.ren, w.value - len(msg) * 8 - 12, 10, msg, 2, (255, 140, 100))

    # ------------------------------------------------------------ v0.5.3 Mirror mode
    def make_audio(self):
        say = self.logger or (lambda m: print(m, flush=True))
        return AudioRoute(os.path.join(HERE, ".audio-loopback.state"), self.a.audio_latency, enabled=self.a.audio, log=say,
                          settle_s=getattr(self.a, "audio_settle", 3.0))

    def release_vita(self):
        """Everything this app holds on the Vita, released in the order the plugin needs before
        alt 1: audio loopback off, panel back to default, NEUTRAL + controls closed, UVC idle."""
        try: self.audio.stop()
        except Exception: pass
        self.screen.close()
        self.controls.stop()
        if self.cap is not None:
            try: self.cap.close()
            except Exception: pass
            self.cap = None
        self.have_frame = False

    def _mirror_skipped(self, now):
        """Mirror stays off, with one plain log line. Stopping an already-running worker is separate."""
        line = vitalink_platform.skip_line("mirror")
        print(line, flush=True)
        if self.logger: self.logger(line)
        self.toast, self.toast_until = "MIRROR IS A STEAM DECK FEATURE", now + 4

    def toggle_mirror(self, now):
        """View/Select + R1, F9: Mirror on (worker starts, window closes back to Steam) or off."""
        if self.mirror_on:
            self.stop_mirror(now)       # a worker left running by an earlier run can always be stopped
            return
        if not vitalink_platform.deck_feature_allowed("mirror"):
            self._mirror_skipped(now)
            return
        if not getattr(self.a, "experimental_mirror", False):
            self.toast, self.toast_until = "MIRROR ISN'T IN THIS RELEASE", now + 3
            return
        self.start_mirror(now)

    MIRROR_WAIT_S = 10.0     # worker start: capture (up to 5 s for the first frame) + USB

    def mirror_precheck(self):
        """None when Mirror can start, else the reason to show. Checks the plugin the Vita runs
        NOW: a Mirror build answers bcdDevice 0x0102; 0x0101 means the old plugin is still loaded
        (kernel plugins only change on a full Vita restart)."""
        try:
            import vitalink_mirror
            bcd = vitalink_mirror.vita_bcd()
        except Exception:
            return None
        if bcd is None:
            return None              # cannot tell (no libusb / no Vita): let the worker report
        if bcd < 0x0102:
            return "VITA PLUGIN 0x%04X HAS NO MIRROR MODE - NEEDS THE EXPERIMENTAL PLUGIN BUILD" % bcd
        return None

    def start_mirror(self, now):
        if not vitalink_platform.deck_feature_allowed("mirror"):
            self._mirror_skipped(now)
            return
        if self.mapper is not None:
            return
        self.doctor = None
        why = self.mirror_precheck()
        if why:
            self.toast, self.toast_until = why, now + 8
            if self.logger: self.logger("mirror: not started: %s" % why.lower())
            print("mirror: not started: %s" % why.lower(), flush=True)
            return
        self.release_vita()
        time.sleep(0.3)                        # UVC stream idle and NEUTRAL delivered before alt 1
        if self.mirror.start():
            self.mirror_on = True
            self.mirror_next_check = now + 1.0
            self.mirror_wait_until = now + self.MIRROR_WAIT_S   # the window stays until the worker says running
            self.mirror_exit_at = None
            self.toast, self.toast_until = "STARTING MIRROR...", now + self.MIRROR_WAIT_S
            if self.logger: self.logger("mirror: starting (source %s)" % self.mirror.source)
        else:
            self.toast = ("MIRROR FAILED: %s" % self.mirror.last_error)[:56].upper()
            self.toast_until = now + 5
            self.resume_normal(now)

    def stop_mirror(self, now):
        self.mirror_exit_at = None
        if not self.mirror.stop():
            self.toast, self.toast_until = "MIRROR DID NOT STOP - SEE mirror-worker.log", now + 5
            return
        self.mirror_on = False
        self.toast, self.toast_until = "MIRROR OFF - BACK TO VITA LINK", now + 3
        self.resume_normal(now)

    def resume_normal(self, now):
        self.controls.next_try = 0.0           # reclaim USB controls on the next tick
        self.next_cap_try = 0.0
        self.audio = self.make_audio().start()

    def mirror_failed(self, now, reason):
        self.mirror.stop()
        self.mirror_on, self.mirror_wait_until, self.mirror_exit_at = False, None, None
        text = ("MIRROR FAILED: %s" % reason).upper()
        self.toast, self.toast_until = text[:70], now + 10
        print("mirror: failed: %s" % reason, flush=True)
        if self.logger: self.logger("mirror: failed: %s" % reason)
        self.resume_normal(now)

    def mirror_tick(self, now):
        """While Mirror runs: wait for the worker to report running before closing the window
        (a failure stays on screen instead), notice the worker ending by itself (Vita unplugged,
        SELECT+START on the Vita) and go back to normal; close the window when it is time."""
        if self.mirror_exit_at is not None and now >= self.mirror_exit_at:
            self.mirror_exit_at = None
            self.running = False
            return
        if now < self.mirror_next_check:
            return
        self.mirror_next_check = now + (0.25 if getattr(self, "mirror_wait_until", None) else 2.0)
        state, detail = self.mirror.status()
        if getattr(self, "mirror_wait_until", None):
            if state == "running":
                self.mirror_wait_until = None
                self.toast, self.toast_until = "MIRROR ON - VITA LINK CLOSES, LAUNCH A GAME", now + 3
                if self.logger: self.logger("mirror: running (%s)" % detail)
                if not getattr(self.a, "mirror_stay", False):
                    self.mirror_exit_at = now + 2.0
                return
            if state in ("failed", "stopped"):
                return self.mirror_failed(now, detail or state)
            if not self.mirror.running():
                return self.mirror_failed(now, "the worker exited - see mirror-worker.log")
            if now >= self.mirror_wait_until:
                return self.mirror_failed(now, "no answer from the worker in %.0f s - see mirror-worker.log" % self.MIRROR_WAIT_S)
            return
        if not self.mirror.running():
            self.mirror_on = False
            self.toast, self.toast_until = ("MIRROR ENDED: %s" % (detail or "worker gone")).upper()[:70], now + 5
            self.resume_normal(now)

    def render_mirror(self, now):
        sdl2.SDL_SetRenderDrawColor(self.ren, 0, 0, 0, 255)
        sdl2.SDL_RenderClear(self.ren)
        _, w, h = self.dst_rect()
        head = ("STARTING MIRROR..." if getattr(self, "mirror_wait_until", None) else "MIRROR IS ON: DECK SCREEN -> VITA")
        lines = [(head, (120, 255, 160)),
                 ("", None),
                 ("SELECT+R1 (F9)  STOP MIRROR, BACK TO VITA LINK", (230, 230, 230)),
                 ("HOLD SELECT+START  CLOSE, MIRROR KEEPS RUNNING", (230, 230, 230)),
                 ("ON THE VITA: HOLD SELECT+START 2 S = STOP", (180, 180, 180)),
                 ("LOG: mirror-worker.log", (140, 140, 140))]
        y = max(10, h // 2 - len(lines) * 18)
        for text, col in lines:
            if text: draw_text(self.ren, max(10, w // 2 - len(text) * 6), y, text, 3, col)
            y += 36
        if now < self.toast_until and self.toast != head:
            draw_text(self.ren, max(10, w // 2 - len(self.toast) * 6), h - 58, self.toast, 3, (120, 255, 160))

    def ui_signature(self, now):
        """Everything the window shows besides the video picture, as a comparable tuple (PresentPacer redraws when
        it changes). Cheap: the heavy overlay stats are only read while the overlay is up."""
        ov = self.overlay or now < self.overlay_until
        cursor = self.last_mouse_move if (self.fullscreen and now - self.last_mouse_move < 2.0) else None
        toast = self.toast if now < self.toast_until else None
        extra = None
        if ov:
            # overlay numbers: refreshed on new video frames, and every 0.1 s while the video is stalled
            extra = (self.input_line, self.iv_text, round(self.fps), self.link.status,
                     int(now * 10) if now - self.last_frame_t > 0.1 else None)
        return (ov, toast, cursor, self.cap_err, self.have_frame, self.doctor is not None, self.mapper is not None, extra)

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
        else:
            self.draw_badge()
        if self.doctor is not None:
            self.draw_doctor(w, h)
        if now < self.toast_until:
            sdl2.SDL_SetRenderDrawBlendMode(self.ren, sdl2.SDL_BLENDMODE_BLEND)
            sdl2.SDL_SetRenderDrawColor(self.ren, 0, 0, 0, 190)
            tw = len(self.toast) * 12 + 24
            sdl2.SDL_RenderFillRect(self.ren, sdl2.SDL_Rect(w // 2 - tw // 2, h - 70, tw, 44))
            draw_text(self.ren, w // 2 - tw // 2 + 12, h - 58, self.toast, 3, (120, 255, 160))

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
        self.ren_creates += 1
        info = sdl2.SDL_RendererInfo(); sdl2.SDL_GetRendererInfo(self.ren, ctypes.byref(info))
        self.renderer_name = info.name.decode()
        sdl2.SDL_SetYUVConversionMode(0)  # SDL_YUV_CONVERSION_JPEG = 0  # Vita sends full-range BT.601
        self.tex, self.tex_size = None, None
        self.ensure_texture()
        self.open_first_pad()
        if getattr(self, "open_mapper_at_start", False): self.open_mapper(time.monotonic())
        self.link.start()
        def say(m):   # a closed pipe (Steam killed tee first) must never stop the cleanup
            try: print(m, flush=True)
            except (OSError, ValueError): pass
        self.mirror_on = self.mirror.running()     # Mirror left running by an earlier Vita Link
        if self.mirror_on:
            print("mirror: worker is running; USB, video and audio stay untouched until Mirror is stopped", flush=True)
            self.mirror_next_check = time.monotonic() + 2.0
            self.audio = AudioRoute(os.path.join(HERE, ".audio-loopback.state"), a.audio_latency, enabled=False, log=(self.logger or say))
        else:
            self.audio = AudioRoute(os.path.join(HERE, ".audio-loopback.state"), a.audio_latency, enabled=a.audio,
                                    log=(self.logger or say), settle_s=getattr(a, "audio_settle", 3.0)).start()
        atexit.register(lambda: self.audio.stop())   # self.audio is replaced when Mirror stops
        def on_signal(signum, frame):
            # v0.5.2: unload the Vita audio first - Steam may SIGKILL us soon after SIGTERM
            try: self.audio.stop()
            except Exception: pass
            if not self.running:          # second signal: give up waiting
                os._exit(1)               # the plugin relights the Vita panel when packets stop
            self.running = False
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(sig, on_signal)
        print("Vita Link %s: renderer=%s host=%s controls=%s pad=%s" % (VERSION, self.renderer_name, a.host, a.controls,
              pad_describe(self.pad)), flush=True)
        if os.environ.get("VITALINK_LSFG"):   # started through run-lsfg.sh: say what is active (last-run.log)
            print("frame generation launcher: GL=%s zink=%s lsfg profile=%s video=%s@%d%s" % (gl_renderer_string(),
                  os.environ.get("MESA_LOADER_DRIVER_OVERRIDE", "off"), os.environ.get("LSFG_PROCESS", "?"),
                  video_mode_name(a.capture, a.fps), a.fps, " (VITALINK_FPS)" if fps_from_env() else ""), flush=True)
            print("frame generation pacing: %s%s" % ("present on new video / UI change only, control tick %d Hz" % round(1 / CONTROL_TICK_S)
                  if self.paced else "off (present every pass)", "  debug: lsfg: lines every second" if self.lsfg_debug else ""), flush=True)
        if os.environ.get("VITALINK_LSFG") and os.environ.get("VITALINK_LSFG_INFO"):
            print("frame generation " + os.environ["VITALINK_LSFG_INFO"], flush=True)
        print("stick Y unwrap: %s" % ("on (HIDAPI Deck pad)" if self.pad_wraps() else "off"), flush=True)
        print("profile=%s sticks=%dHz step=%d deadzone=%.2f%s%s" % (self.profile, a.stick_hz, a.stick_step, a.deadzone,
              " wifi-saver" if a.wifi_saver else "", " log=" + a.log_file if a.log else ""), flush=True)
        if self.logger:
            self.logger("pad: %s" % (sdl2.SDL_GameControllerName(self.pad).decode() if self.pad else "none"))
        t_start = time.monotonic()
        pace_stats = {}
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
            if (not self.mirror_on and getattr(self.a, "experimental_mirror", False)
                    and getattr(self.a, "start_mode", "normal") == "mirror" and not getattr(self, "start_mode_done", False)):
                self.start_mode_done = True        # START_MODE=mirror / --mode mirror: straight into Mirror
                self.start_mirror(now)
            self.start_mode_done = True
            if self.mirror_on:                     # the worker owns the Vita: no capture, no controls
                self.build_desired(now)            # only for the Select combos (R1 = stop, Start = exit)
                self.mirror_tick(now)
                self.render_mirror(now)
                sdl2.SDL_RenderPresent(self.ren)
                time.sleep(0.016)
                continue
            self.try_open_capture()
            self.new_frame = self.pump_video()
            if self.new_frame: self.last_frame_t = now
            if self.mapper is not None:   # v0.5 visual mapper: nothing reaches the Vita while it is open
                self.mapper.tick(now)
                self.controls.tick(now, {})
                self.screen.tick(now)
                if self.mapper is not None: self.mapper.render(now)
                else: self.render(now)
                sdl2.SDL_RenderPresent(self.ren)
            elif not self.paced:
                self.controls.tick(now, self.build_desired(now))
                self.screen.tick(now)
                self.render(now)
                sdl2.SDL_RenderPresent(self.ren)
            else:
                # frame generation: the control tick above/below runs every pass (about 250 a second, independent
                # of the picture); the picture is drawn and presented only when PresentPacer says so
                self.controls.tick(now, self.build_desired(now))
                self.screen.tick(now)
                sig = self.ui_signature(now)
                why = self.pacer.due(now, self.new_frame, sig, always=self.doctor is not None)
                if why:
                    self.render(now)
                    t_p = time.monotonic()
                    sdl2.SDL_RenderPresent(self.ren)
                    pt = time.monotonic() - t_p
                    self.pacer.done(now, why, sig)
                    pace_stats["present_max"] = max(pace_stats.get("present_max", 0.0), pt)
                pace_stats["passes"] = pace_stats.get("passes", 0) + 1
                gap = now - pace_stats.get("last_pass", now)
                pace_stats["last_pass"] = now
                pace_stats["gap_max"] = max(pace_stats.get("gap_max", 0.0), gap)
                if self.lsfg_debug and now - pace_stats.setdefault("t0", now) >= 1.0:
                    self.lsfg_report(now, pace_stats)
            if now - self.fps_t >= 1.0:
                self.fps, self.frames, self.fps_t = self.frames / (now - self.fps_t), 0, now
                if len(self.iv_win) >= 10:
                    w = sorted(self.iv_win)
                    late = sum(1 for v in w if v > 1.5 * (1000.0 / max(1, a.fps)))
                    self.iv_text = "GAP AVG %.1f MAX %.0f MS  LATE %d/%d  SKIP %d" % (sum(w) / len(w), w[-1], late, len(w), self.cap.superseded if self.cap else 0)
                    if self.logger: self.logger("video %.1f fps %s" % (self.fps, self.iv_text.lower()))
            if self.paced and self.mapper is None:
                time.sleep(max(0.0, CONTROL_TICK_S - (time.monotonic() - now)))   # ~250 Hz control tick, never waits on the display
            elif a.no_vsync: time.sleep(0.002)
            if a.quit_after and now - t_start > a.quit_after:
                if a.dump: self.dump(a.dump)
                self.running = False
        self.audio.stop()
        self.screen.close()
        self.controls.stop()
        if not self.link.paused:
            self.link.update({}); time.sleep(0.15)
        self.link.stop()
        if a.verbose:
            for entry in self.link.log:
                print("[sent]", entry, flush=True)
        if self.cap: self.cap.close()
        sdl2.SDL_Quit()
        return 0

    def lsfg_report(self, now, st):
        """LSFG_DEBUG=1: one line a second in last-run.log, to see pacing: passes = control ticks, presents split by cause."""
        p = self.pacer
        print("lsfg: passes=%d presents=%d (frame=%d ui=%d heartbeat=%d) video=%.0f/s tick-gap-max=%.0f ms present-max=%.0f ms "
              "textures=%d renderers=%d overlay-toggles=%d" % (
              st.get("passes", 0), p.presents - st.get("p0", 0), p.new_frame_presents - st.get("f0", 0),
              p.ui_presents - st.get("u0", 0), p.heartbeat_presents - st.get("h0", 0), self.fps,
              st.get("gap_max", 0.0) * 1000, st.get("present_max", 0.0) * 1000, self.tex_creates, self.ren_creates,
              self.overlay_toggles), flush=True)
        st.clear()
        st.update(p0=p.presents, f0=p.new_frame_presents, u0=p.ui_presents, h0=p.heartbeat_presents, t0=now, last_pass=now)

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
    ap.add_argument("--device", help="force /dev/videoN (default: find 'PSVita' or 'vitastream')")
    ap.add_argument("--fps", type=int, default=None, choices=(30, 60), help="video rate asked of the Vita (default 60; 30 = steady 30 fps games)")
    ap.add_argument("--capture", default=None, help="video size asked of the Vita: 960x544 (default), 896x504, 864x488, 480x272")
    ap.add_argument("--fullscreen", action="store_true")
    ap.add_argument("--smooth", action="store_true", help="smooth (linear) scaling; default nearest")
    ap.add_argument("--deadzone", type=float, default=None, help="stick deadzone 0-1 (default 0.15, Wi-Fi saver 0.20)")
    ap.add_argument("--stick-hz", type=int, default=None, help="max stick updates per second (default 30; v0.1 was 60)")
    ap.add_argument("--stick-step", type=int, default=None, help="round stick values to this step of 0-255 (default 2)")
    ap.add_argument("--wifi-saver", action="store_true", help="lighter Wi-Fi use: 20 Hz sticks, step 6, deadzone 0.20")
    ap.add_argument("--profile", help="button layout: default, shooter or classic (overrides PROFILE in vitalink.conf)")
    ap.add_argument("--conf", default=os.path.join(HERE, "vitalink.conf"), help="settings file (MAP_*, PROFILE)")
    ap.add_argument("--log", action="store_true", help="write every command sent + pad button changes to vitalink.log")
    ap.add_argument("--log-file", default=os.path.join(HERE, "vitalink.log"))
    ap.add_argument("--print-map", action="store_true", help="show the button mapping and exit")
    ap.add_argument("--mapping", help="visual-mapper profile name in mappings/ (default: the last one saved; MAPPING=off in vitalink.conf = old PROFILE/MAP_*)")
    ap.add_argument("--mode", choices=("normal", "mirror"), default=None, help="mirror: start straight into Mirror (Deck screen on the Vita); conf START_MODE")
    ap.add_argument("--mirror-stay", action="store_true", default=None, help="keep the window open after Mirror starts (Desktop Mode); conf MIRROR_STAY=1")
    ap.add_argument("--mapper", action="store_true", help="open the visual control mapper at start (in the app: View+D-pad Up or F5)")
    ap.add_argument("--touchscreen", choices=("front", "rear"), default=None, help="what the Deck touchscreen drives on the Vita (View+D-pad Left / F6 toggles)")
    ap.add_argument("--mouse", choices=("touch", "right-stick"), default=None, help="mouse/trackpad cursor: touch (default) or Vita right stick")
    ap.add_argument("--no-audio", action="store_true", help="don't play the Vita's USB audio (vitastream) on this device")
    ap.add_argument("--audio-latency", type=int, default=None, help="Vita audio buffer in ms (default 30)")
    ap.add_argument("--controls", choices=("auto", "usb", "wifi"), default=None,
                    help="controls transport: auto (USB if the Vita Link plugin is found, else Wi-Fi), usb, wifi")
    ap.add_argument("--vita-screen", choices=("auto", "on", "off"), default=None,
                    help="Vita's own screen while streaming: auto/off = backlight off while streaming (default auto), on = leave it alone")
    ap.add_argument("--doctor", action="store_true",
                    help="'why isn't it working?': check USB, video, audio and controls, print a "
                         "redacted report and exit (non-zero when something is broken)")
    ap.add_argument("--doctor-report", metavar="PATH", help="with --doctor: also write the report to PATH")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--no-vsync", action="store_true")
    ap.add_argument("--verbose", action="store_true", help="print every command line sent, with round-trip ms")
    ap.add_argument("--dry-run", action="store_true", help="print commands instead of sending them")
    ap.add_argument("--size", default="960x544", help="window size when not fullscreen, e.g. 1280x800")
    ap.add_argument("--trace-input", action="store_true", help="log every change of what is sent to the Vita (raw Deck sticks, sent sticks, buttons, touch) to vitalink-input-trace.log")
    ap.add_argument("--quit-after", type=float, default=0, help=argparse.SUPPRESS)
    ap.add_argument("--dump", help=argparse.SUPPRESS)
    ap.add_argument("--test-keys", default="", help=argparse.SUPPRESS)  # e.g. "1.0:down:DOWN,1.1:up:DOWN"
    a = ap.parse_args()
    a.size = tuple(int(v) for v in a.size.lower().split("x"))
    a.conf = read_conf(a.conf)
    a.video_remember = a.conf.get("VIDEO_REMEMBER", "1").strip().lower() not in ("0", "off", "no", "false")
    if a.fps is None: a.fps = fps_from_env()   # run-lsfg.sh LSFG_FPS: this launch only
    saved_size = saved_fps = None
    if a.video_remember and a.fps is None and a.capture is None:
        try:   # last Select+B pick
            sz, fp = open(os.path.join(HERE, VIDEO_MODE_FILE)).read().split()
            saved_size, saved_fps = sz, int(fp)
        except (OSError, ValueError):
            pass
    if a.fps is None:
        a.fps = saved_fps if saved_fps in (30, 60) else (30 if a.conf.get("VIDEO_FPS", "").strip() == "30" else 60)
    cap = (a.capture or saved_size or a.conf.get("VIDEO_SIZE", "") or "960x544").strip().lower()
    try:
        a.capture = tuple(int(v) for v in cap.split("x"))
        assert a.capture in CAPTURE_SIZES
    except Exception:
        print("video size %s is not one of %s, using 960x544" % (cap, ", ".join("%dx%d" % c for c in CAPTURE_SIZES)), flush=True)
        a.capture = (960, 544)
    yes = lambda k: a.conf.get(k, "").lower() in ("1", "yes", "true", "on")
    a.wifi_saver = a.wifi_saver or yes("WIFI_SAVER")
    a.log = a.log or yes("VITALINK_LOG")
    a.trace_input = a.trace_input or yes("TRACE_INPUT") or os.environ.get("VITALINK_TRACE_INPUT", "") in ("1", "yes", "on")
    # v0.5.0: Mirror is experimental and hidden unless EXPERIMENTAL_MIRROR=1 (conf) or VITALINK_EXPERIMENTAL_MIRROR=1.
    a.experimental_mirror = yes("EXPERIMENTAL_MIRROR") or os.environ.get("VITALINK_EXPERIMENTAL_MIRROR", "") in ("1", "yes", "on", "true")
    a.start_mode = (a.mode or a.conf.get("START_MODE", "normal")).strip().lower()
    if a.start_mode not in ("normal", "mirror"): a.start_mode = "normal"
    a.mirror_stay = bool(a.mirror_stay) or a.conf.get("MIRROR_STAY", "").strip().lower() in ("1", "yes", "on", "true")
    a.mirror_source = a.conf.get("MIRROR_SOURCE", "pipewire").strip().lower() or "pipewire"
    if a.mirror_source not in ("auto", "pipewire", "kmsgrab", "x11grab", "test"): a.mirror_source = "pipewire"
    a.vita_screen = (a.vita_screen or a.conf.get("VITA_SCREEN", "auto")).strip().lower()
    if a.vita_screen not in ("auto", "on", "off"):
        print("vitalink.conf: VITA_SCREEN=%s is not auto/on/off, using auto" % a.vita_screen, flush=True); a.vita_screen = "auto"
    if a.controls is None:
        a.controls = a.conf.get("CONTROLS", "auto").strip().lower()
        if a.controls not in ("auto", "usb", "wifi"):
            print("vitalink.conf: CONTROLS=%s is not auto/usb/wifi, using auto" % a.controls, flush=True); a.controls = "auto"
    if a.dry_run: a.controls = "wifi"
    a.audio = not a.no_audio and a.conf.get("AUDIO", "on").lower() not in ("0", "off", "no", "false")
    num = lambda k, f, d: f(a.conf[k]) if a.conf.get(k) else d
    if a.audio_latency is None: a.audio_latency = num("AUDIO_LATENCY_MS", int, 30)
    try: a.audio_settle = max(0.0, num("AUDIO_SETTLE_S", float, 3.0))   # 0 = no settle reload after plug-in
    except ValueError: a.audio_settle = 3.0
    if a.deadzone is None: a.deadzone = num("DEADZONE", float, 0.20 if a.wifi_saver else 0.15)
    a.anti_deadzone = max(0.0, min(0.9, num("ANTI_DEADZONE", float, 0.0)))
    a.stick_outer = max(0.5, min(1.0, num("STICK_OUTER", float, 1.0)))
    a.stick_cap = parse_stick_cap(a.conf.get("STICK_RANGE_CAP", ""))
    if a.conf.get("STICK_RANGE_CAP", "").strip() and a.stick_cap is None and a.conf["STICK_RANGE_CAP"].strip().lower() not in ("0", "off", "no", "false"):
        print("vitalink.conf: STICK_RANGE_CAP=%s is not lo-hi (e.g. 2-253), ignoring" % a.conf["STICK_RANGE_CAP"], flush=True)
    a.mouse_gain = num("MOUSE_GAIN", float, 0.08)
    a.touchscreen = (a.touchscreen or a.conf.get("TOUCHSCREEN", "front")).strip().lower()
    if a.touchscreen not in ("front", "rear"): a.touchscreen = "front"
    a.mouse = (a.mouse or a.conf.get("MOUSE", "touch")).strip().lower()
    if a.mouse not in ("touch", "right-stick"): a.mouse = "touch"
    if a.stick_hz is None: a.stick_hz = num("STICK_HZ", int, 20 if a.wifi_saver else 30)
    if a.stick_step is None: a.stick_step = num("STICK_STEP", int, 6 if a.wifi_saver else 2)
    if a.doctor:
        import vitalink_doctor
        checks = vitalink_doctor.run_all({"version": VERSION, "audio_enabled": a.audio,
                                          "controls": None, "streaming": False})
        report = vitalink_doctor.format_report(checks, {"version": VERSION})
        print(report, flush=True)
        if a.doctor_report:
            try:
                with open(a.doctor_report, "w") as f:
                    f.write(report + "\n")
                print("report written to %s" % a.doctor_report, flush=True)
            except OSError as e:
                print("could not write %s: %s" % (a.doctor_report, e), flush=True)
        return 0 if vitalink_doctor.verdict(checks) != vitalink_doctor.FAIL else 1
    if a.print_map:
        vis, vprob = (None, []) if a.profile else load_visual_mapping(a.conf, name=a.mapping)
        if vis is not None:
            _, mapping, problems = build_mapping(a.conf, spec=vis.to_spec()); prof = "%s (visual mapper, mappings/%s.json)" % (vis.name, vmap.safe_name(vis.name))
            st = vis.stick_sources(); print("sticks: Vita left <- %s, Vita right <- %s" % (st["left-stick"], st["right-stick"]))
            for k, toks in sorted(vis.key_bindings().items()): print("  key %-8s -> %s" % (k, "+".join(toks)))
        else:
            prof, mapping, problems = build_mapping(a.conf, a.profile)
        problems = problems + vprob
        print("profile:", prof)
        for name in PAD_NAMES:
            if name in mapping:
                print("  %-10s -> %s" % (name, " + ".join(t[1] if t[0] == "btn" else "%s %d,%d" % (t[1][6:], t[2][0], t[2][1]) for t in mapping[name]) or "none"))
        print("  BACK       -> select (tap) / Select+Y overlay, Select+X PS, Select+A scaling, Select+B video mode, Select+Down Vita screen, Select+Up mapper, Select+Left touchscreen front/rear, hold Select+Start exit")
        for p in problems: print("problem:", p)
        print("sticks: %d Hz, step %d, deadzone %.2f%s" % (a.stick_hz, a.stick_step, a.deadzone, "  (Wi-Fi saver)" if a.wifi_saver else ""))
        return 1 if problems else 0
    app = App(a)
    if a.mapper: app.open_mapper_at_start = True
    for item in filter(None, a.test_keys.split(",")):
        t, kind, name = item.split(":")
        app.test_events.append((float(t), kind, sdl2.SDL_GetKeyFromName(name.encode())))
    return app.run()

if __name__ == "__main__":
    rc = main()
    # Everything is already closed by App.run(). Skip interpreter teardown: pyusb/libusb finalizers
    # racing daemon threads crashed v0.4.2/v0.4.3 at exit (GPF in libusb).
    try: sys.stdout.flush(); sys.stderr.flush()
    except Exception: pass
    os._exit(rc or 0)
