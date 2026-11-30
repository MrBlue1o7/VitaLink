#!/usr/bin/env python3
"""Vita Link wired input sender (prototype, P1).

Sends 64-byte "VL" v1 state packets to the vitastream-vitalink plugin's vendor
interface (class 0xFF, subclass 'V', protocol 'L') over the same USB cable that
carries video and audio. Only that interface is claimed; uvcvideo and
snd-usb-audio keep the others.

Rules the sender follows (the Vita relies on them):
  * send on every change, and resend the current state every 100 ms
    (the Vita releases everything after 250 ms of silence);
  * send a NEUTRAL packet on exit, and never leave buttons held on purpose.

Needs pyusb (pure Python, BSD) and libusb-1.0 (already on SteamOS). Not installed
anywhere yet: P1 only builds and tests this on the build box.
MIT licensed, like the rest of the Vita Link app.
"""
import argparse
import collections
import ctypes.util
import errno
import os
import struct
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(HERE, "vendor")) and os.path.join(HERE, "vendor") not in sys.path:
    sys.path.insert(0, os.path.join(HERE, "vendor"))

VID, PID = 0x054C, 0x1337
IF_CLASS, IF_SUBCLASS, IF_PROTOCOL = 0xFF, ord("V"), ord("L")
VERSION = 1
FLAG_NEUTRAL, FLAG_KEEPALIVE = 0x01, 0x02
KEEPALIVE_S = 0.100
TOUCH_MAX_X, TOUCH_MAX_Y = 1919, 1087

BUTTONS = {  # vitacompanion / SceCtrl kernel bits
    "select": 0x1, "l3": 0x2, "r3": 0x4, "start": 0x8, "up": 0x10, "right": 0x20,
    "down": 0x40, "left": 0x80, "l": 0x100, "l2": 0x100, "r": 0x200, "r2": 0x200,
    "l1": 0x400, "r1": 0x800, "triangle": 0x1000, "circle": 0x2000, "cross": 0x4000,
    "square": 0x8000, "ps": 0x10000,
}
_FMT = "<2sBBHHI4BBBBB8H8HI8s"
# Packet byte 19 (plugin bcdDevice >= 0x0101): Vita panel backlight request while streaming.
DISPLAY_DEFAULT, DISPLAY_ON, DISPLAY_OFF = 0, 1, 2
DISPLAY_MIN_BCD = 0x0101
# One lock around EVERY libusb call from any thread (probe, open, write, release, dispose).
# v0.4.3 and older could dispose a handle on one thread while another was inside libusb,
# which crashed the whole app (general protection fault in libusb) on replug/exit.
USB_LOCK = threading.RLock()
assert struct.calcsize(_FMT) == 64


class State:
    """What the Vita should see right now. Touch: list of up to 4 (x, y) per panel."""

    def __init__(self):
        self.buttons = 0
        self.left = None   # (x, y) 0..255 or None = released/centred
        self.right = None
        self.front = []
        self.rear = []

    def copy(self):
        s = State()
        s.buttons, s.left, s.right = self.buttons, self.left, self.right
        s.front, s.rear = list(self.front), list(self.rear)
        return s

    def key(self):
        return (self.buttons, self.left, self.right, tuple(self.front), tuple(self.rear))


def find_libusb():
    """Path of a usable libusb-1.0 (SteamOS ships /usr/lib/libusb-1.0.so.0), or None."""
    cands = [os.environ.get("VITALINK_LIBUSB"), os.path.join(HERE, "vendor", "libusb-1.0.so.0"),
             ctypes.util.find_library("usb-1.0"), "/usr/lib/libusb-1.0.so.0", "/usr/lib64/libusb-1.0.so.0",
             "/usr/lib/x86_64-linux-gnu/libusb-1.0.so.0"]
    for c in cands:
        if not c:
            continue
        try:
            ctypes.CDLL(c)
            return c
        except OSError:
            continue
    return None


_BACKEND = None


def get_backend():
    global _BACKEND
    if _BACKEND is None:
        import usb.backend.libusb1 as lb
        path = find_libusb()
        if not path:
            raise UsbUnavailable("no-libusb", "libusb-1.0 not found")
        _BACKEND = lb.get_backend(find_library=lambda _name: path)
        if _BACKEND is None:
            raise UsbUnavailable("no-libusb", "libusb-1.0 at %s did not load" % path)
    return _BACKEND


class UsbUnavailable(Exception):
    """reason: no-pyusb | no-libusb | no-device | stock-plugin | no-permission | busy | error"""

    def __init__(self, reason, msg):
        super().__init__(msg)
        self.reason = reason


def _clamp(v, hi):
    return max(0, min(hi, int(v)))


def state_from_desired(d):
    """Vita Link app 'desired' dict -> State. Keys: btn:<name>, stick:left-stick/right-stick,
    touch:front-touch N / touch:rear-touch N (N = slot 0-3)."""
    s = State()
    front, rear = {}, {}
    for k, v in d.items():
        if not v:
            continue
        kind, name = k.split(":", 1)
        if kind == "btn":
            s.buttons |= BUTTONS.get(name, 0)
        elif kind == "stick":
            xy = (_clamp(v[0], 255), _clamp(v[1], 255))
            if name.startswith("left"):
                s.left = xy
            elif name.startswith("right"):
                s.right = xy
        elif kind == "touch":
            panel, _, slot = name.partition(" ")
            slot = int(slot or 0)
            xy = (_clamp(v[0], TOUCH_MAX_X), _clamp(v[1], TOUCH_MAX_Y))
            (front if panel.startswith("front") else rear)[slot] = xy
    # keep slot numbers stable (a slot never "jumps" to another finger's position)
    s.front = [front.get(i) for i in range(4)]
    s.rear = [rear.get(i) for i in range(4)]
    return s


def _touch(points):
    mask, xy = 0, [0] * 8
    for i, p in enumerate(points[:4]):
        if p is None:
            continue
        x, y = int(p[0]), int(p[1])
        if not (0 <= x <= TOUCH_MAX_X and 0 <= y <= TOUCH_MAX_Y):
            raise ValueError("touch point out of range: %r" % ((x, y),))
        mask |= 1 << i
        xy[2 * i], xy[2 * i + 1] = x, y
    return mask, xy


def build_packet(state, seq, flags=0, now_ms=None, display=DISPLAY_DEFAULT):
    if now_ms is None:
        now_ms = int(time.monotonic() * 1000)
    active = (1 if state.left else 0) | (2 if state.right else 0)
    lx, ly = state.left or (128, 128)
    rx, ry = state.right or (128, 128)
    fm, fxy = _touch(state.front)
    rm, rxy = _touch(state.rear)
    return struct.pack(_FMT, b"VL", VERSION, flags & 0xFF, seq & 0xFFFF, 64,
                       state.buttons & 0x1FFFF, lx, ly, rx, ry, active, fm, rm, display & 0xFF,
                       *fxy, *rxy, now_ms & 0xFFFFFFFF, bytes(8))


class UsbInputSender:
    """Owns the vendor interface; thread-safe set_state(); keepalive thread."""

    def __init__(self, timeout_ms=20, log=print):
        self.timeout_ms, self.log = timeout_ms, log
        self.dev = self.ep = self.intf = None
        self.seq = 0
        self.state = State()
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.stop_evt = threading.Event()
        self.thread = None
        self.stats = {"sent": 0, "errors": 0, "reconnects": 0, "max_write_ms": 0.0}
        self.writes = collections.deque(maxlen=4000)  # (monotonic, ms)
        self.status, self.last_err = "idle", ""
        self.reconnect = True  # CLI: keep retrying; the app sets False and decides itself
        self.display = DISPLAY_DEFAULT
        self.supports_display = False

    # --- device -----------------------------------------------------------
    def open(self):
        with USB_LOCK:
            self._open_locked()

    def _open_locked(self):
        try:
            import usb.core
            import usb.util
        except ImportError as e:
            raise UsbUnavailable("no-pyusb", "pyusb missing (%s)" % e)
        dev = usb.core.find(idVendor=VID, idProduct=PID, backend=get_backend())
        if dev is None:
            raise UsbUnavailable("no-device", "vitastream device 054c:1337 not found (cable? plugin?)")
        try:
            cfg = dev.get_active_configuration()
            intf = usb.util.find_descriptor(cfg, bInterfaceClass=IF_CLASS,
                                            bInterfaceSubClass=IF_SUBCLASS, bInterfaceProtocol=IF_PROTOCOL)
            if intf is None:
                raise UsbUnavailable("stock-plugin", "no Vita Link input interface: stock vitastream is loaded")
            ep = usb.util.find_descriptor(intf, custom_match=lambda e:
                                          usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_OUT)
            if ep is None:
                raise UsbUnavailable("stock-plugin", "Vita Link interface has no OUT endpoint")
            # Never detach uvcvideo/snd-usb-audio; this interface has no kernel driver.
            try:
                if dev.is_kernel_driver_active(intf.bInterfaceNumber):
                    raise UsbUnavailable("busy", "a kernel driver owns the Vita Link interface; not detaching it")
            except NotImplementedError:
                pass
            usb.util.claim_interface(dev, intf.bInterfaceNumber)
        except usb.core.USBError as e:
            usb.util.dispose_resources(dev)
            if e.errno in (errno.EACCES, errno.EPERM):
                raise UsbUnavailable("no-permission", "no permission for the Vita's USB device (udev rule)")
            if e.errno == errno.EBUSY:
                raise UsbUnavailable("busy", "Vita Link interface busy (another Vita Link running?)")
            raise UsbUnavailable("error", "USB error: %s" % e)
        self.dev, self.intf, self.ep = dev, intf, ep
        try: self.supports_display = int(dev.bcdDevice) >= DISPLAY_MIN_BCD
        except Exception: self.supports_display = False
        self.log("vitalink-usbinput: interface %d, endpoint 0x%02x (%s, %d B)" % (
            intf.bInterfaceNumber, ep.bEndpointAddress,
            {2: "bulk", 3: "interrupt"}.get(usb.util.endpoint_type(ep.bmAttributes), "?"), ep.wMaxPacketSize))

    def close_device(self):
        """Idempotent, safe from any thread."""
        with USB_LOCK:
            dev, intf = self.dev, self.intf
            self.dev = self.ep = self.intf = None
            if dev is not None:
                import usb.util
                try:
                    usb.util.release_interface(dev, intf.bInterfaceNumber)
                except Exception:
                    pass
                try:
                    usb.util.dispose_resources(dev)
                except Exception:
                    pass

    def _write(self, flags=0):
        with self.lock:
            pkt = build_packet(self.state, self.seq, flags, display=self.display if self.supports_display else 0)
            self.seq = (self.seq + 1) & 0xFFFF
        t0 = time.monotonic()
        with USB_LOCK:
            ep = self.ep
            if ep is None:
                raise IOError("device closed")
            n = ep.write(pkt, timeout=self.timeout_ms)
        dt = (time.monotonic() - t0) * 1000
        self.stats["sent"] += 1
        self.stats["max_write_ms"] = max(self.stats["max_write_ms"], dt)
        self.writes.append((t0, dt))
        if n != 64:
            raise IOError("short write %d" % n)

    # --- public -----------------------------------------------------------
    def set_state(self, state):
        with self.lock:
            changed = state.key() != self.state.key()
            self.state = state.copy()
        if changed:
            self.wake.set()

    def set_display(self, value):
        """DISPLAY_DEFAULT / DISPLAY_ON / DISPLAY_OFF; sent with the next packet (now)."""
        if value != self.display:
            self.display = value
            self.wake.set()

    def write_stats(self, window=5.0):
        now = time.monotonic()
        ms = sorted(v for t, v in list(self.writes) if now - t <= window)
        if not ms:
            return None, None, 0.0
        return ms[len(ms) // 2], ms[-1], len(ms) / window

    def alive(self):
        return self.thread is not None and self.thread.is_alive() and self.status == "ok"

    def start(self):
        if self.dev is None:
            self.open()
        self.status = "ok"
        self.thread = threading.Thread(target=self._run, name="vl-usbinput", daemon=True)
        self.thread.start()

    def _run(self):
        last = 0.0
        while not self.stop_evt.is_set():
            woke = self.wake.wait(KEEPALIVE_S)
            self.wake.clear()
            if self.stop_evt.is_set():
                break
            try:
                if self.dev is None:
                    self.open()
                    self.stats["reconnects"] += 1
                self._write(0 if woke else FLAG_KEEPALIVE)
                last = time.monotonic()
            except Exception as e:  # unplug, Vita reboot, plugin swap...
                self.stats["errors"] += 1
                self.last_err = str(e)
                self.close_device()
                if not self.reconnect:
                    self.status = "lost"
                    self.log("vitalink-usbinput: lost (%s)" % e)
                    return
                self.log("vitalink-usbinput: %s; retrying in 1 s" % e)
                self.stop_evt.wait(1.0)
        del last

    def stop(self):
        self.stop_evt.set()
        self.wake.set()
        if self.thread:
            self.thread.join(2.0)
            if self.thread.is_alive():   # never touch the handle under a live thread
                self.log("vitalink-usbinput: thread did not stop; leaving the device to it")
                return
        try:
            if self.dev is not None:
                with self.lock:
                    self.state = State()
                self.display = DISPLAY_DEFAULT   # panel back to vitastream.cfg (on) right away
                self._write(FLAG_NEUTRAL)
        except Exception:
            pass  # the Vita's 250 ms watchdog releases anyway
        self.close_device()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("probe", help="find the interface, send one NEUTRAL packet, exit")
    sub.add_parser("probe-quiet", help="find the interface and report access; sends nothing")
    p = sub.add_parser("tap", help="press one button briefly (explicit, harmless test)")
    p.add_argument("button", choices=sorted(BUTTONS))
    p.add_argument("--ms", type=int, default=120)
    p = sub.add_parser("hold-test", help="hold a button then go silent: the Vita must release it within 250 ms")
    p.add_argument("button", choices=sorted(BUTTONS))
    p = sub.add_parser("bench", help="send N state changes as fast as allowed and report write times")
    p.add_argument("--count", type=int, default=500)
    a = ap.parse_args(argv)

    s = UsbInputSender()
    if a.cmd == "probe-quiet":
        try:
            s.open(); ep = s.ep.bEndpointAddress; s.close_device()
            print("USB controls: ready (Vita Link interface, endpoint 0x%02x)" % ep); return 0
        except UsbUnavailable as e:
            print("USB controls: %s (%s)" % (e.reason, e)); return 3
    if a.cmd == "probe":
        s.open(); s._write(FLAG_NEUTRAL); s.close_device(); print("ok"); return 0
    if a.cmd == "tap":
        s.start(); st = State(); st.buttons = BUTTONS[a.button]; s.set_state(st)
        time.sleep(a.ms / 1000); s.set_state(State()); time.sleep(0.05); s.stop(); print(s.stats); return 0
    if a.cmd == "hold-test":
        s.open(); s.state.buttons = BUTTONS[a.button]; s._write(0)
        print("holding %s with no keepalive; it should release on the Vita within ~250 ms" % a.button)
        time.sleep(1.0); s.close_device(); return 0
    if a.cmd == "bench":
        s.open(); times = []
        for i in range(a.count):
            s.state.left = (128 + (i % 2), 128)  # tiny stick wiggle (1/255)
            t0 = time.monotonic(); s._write(0); times.append((time.monotonic() - t0) * 1000)
            time.sleep(0.004)
        s.state = State(); s._write(FLAG_NEUTRAL); s.close_device()
        times.sort()
        print("writes=%d p50=%.3f ms p99=%.3f ms max=%.3f ms" % (len(times), times[len(times) // 2],
              times[int(len(times) * 0.99)], times[-1]))
        return 0
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (UsbUnavailable, RuntimeError, OSError) as e:
        print("vitalink-usbinput: %s" % e, file=sys.stderr)
        sys.exit(2)
