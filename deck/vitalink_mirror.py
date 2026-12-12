#!/usr/bin/env python3
# Vita Link Mirror (v0.5) - put the Deck's screen ON the Vita, over the same USB cable, and play
# with the Vita's own buttons and sticks.
#
# This is the reverse of Vita Link: normally the Vita sends its screen to the Deck, here the host
# writes frames to the vendor interface's OUT endpoint while no video stream is open, so the whole
# USB link carries Deck -> Vita. The Vita's SceCtrl state comes back on EP0, and this app feeds it
# to a uinput virtual gamepad, so any game sees a normal controller.
#
# MIT License. Copyright (c) 2026 MrBlue1o7. THE SOFTWARE IS PROVIDED "AS IS".
#
# Requires the vitastream-vitalink plugin built with VITALINK_MIRROR=1 (bcdDevice 0x0102).
#   python3 vitalink_mirror.py                       # window with preview, 480x272 @ 30
#   python3 vitalink_mirror.py --source test          # no compositor needed, shows a test pattern
#   python3 vitalink_mirror.py --dry-run --duration 5 # exercise the whole pipeline, send nothing
import argparse, ctypes, errno, os, signal, struct, subprocess, sys, threading, time, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor"))
sys.path.insert(0, HERE)

VERSION = "0.6.0-dev"
VID, PID = 0x054C, 0x1337
IF_CLASS, IF_SUBCLASS, IF_PROTOCOL = 0xFF, ord("V"), ord("L")
INTERFACE = 4           # the vendor input interface, shared with Vita Link's control packets
ALT_MIRROR = 1          # alternate setting 1 = mirror: bulk frames out, EP0 input in
BCD_MIRROR = 0x0102

# --- mirror protocol (see include/vl_mirror_proto.h in the plugin repository) -------
MAGIC = b"VM"
PROTO = 1
TYPE_CHUNK, TYPE_CONTROL, TYPE_KEEPALIVE = 1, 3, 4
FLAG_FIRST = 0x01
HEADER = struct.Struct("<2sBBHHHHII")   # magic, version, type, flags, frame, index, count, len, crc
HEADER_SIZE = HEADER.size               # 20
assert HEADER_SIZE == 20
INPUT_SIZE = 16
INPUT_MAGIC = b"VI"
INPUT_ALIVE = 0x01
REQ_INPUT = 0x42
MAX_CHUNKS = 64

# --- palette -----------------------------------------------------------------------
BG = (10, 14, 19)
PANEL = (17, 25, 33)
PANEL_HI = (23, 34, 44)
LINE = (34, 48, 60)
TEXT = (232, 241, 245)
MUTED = (126, 147, 160)
ACCENT = (53, 208, 165)
AMBER = (255, 180, 84)
DANGER = (255, 107, 92)


class MirrorError(Exception):
    """reason: no-device | no-mirror | no-permission | busy | error"""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


# ------------------------------------------------------------------ pure protocol helpers
def chunk_size(total, count):
    if total <= 0 or count <= 0:
        return 0
    return (total + count - 1) // count


def chunk_offset(total, count, index):
    if index < 0 or index >= count:
        return total
    return chunk_size(total, count) * index


def build_record(kind, flags, frame_id, index, count, payload, crc=False):
    """One protocol record: the 20-byte header followed by its payload."""
    checksum = (zlib.crc32(payload) & 0xFFFFFFFF) if crc else 0
    return HEADER.pack(MAGIC, PROTO, kind, flags & 0xFF, frame_id & 0xFFFF,
                       index & 0xFFFF, count & 0xFFFF, len(payload), checksum) + payload


def frame_records(frame, frame_id, chunks):
    """A raw RGB565 frame as the records the Vita assembles. Chunk n starts at
    n * ceil(len(chunksize)), exactly as vl_mirror_chunk_offset() computes it."""
    chunks = max(1, min(MAX_CHUNKS, chunks))
    size = chunk_size(len(frame), chunks)
    out = []
    for index in range(chunks):
        start = index * size
        if start >= len(frame):
            break
        payload = frame[start:start + size]
        out.append(build_record(TYPE_CHUNK, FLAG_FIRST if index == 0 else 0, frame_id,
                                index, chunks, payload))
    return out


def parse_input(data):
    """The Vita's EP0 reply -> dict, or None if it is not a valid state."""
    if not data or len(data) < INPUT_SIZE:
        return None
    data = bytes(data)
    if data[0:2] != INPUT_MAGIC or data[2] != 1:
        return None
    return {
        "alive": bool(data[3] & INPUT_ALIVE),
        "buttons": int.from_bytes(data[4:8], "little"),
        "left": (data[8], data[9]),
        "right": (data[10], data[11]),
        "frame": int.from_bytes(data[12:14], "little"),
    }


# ------------------------------------------------------------------ the Deck's screen
class Source:
    """A provider of raw RGB565 little-endian frames of exactly width*height*2 bytes."""

    name = "?"
    detail = ""

    def __init__(self, width, height, fps):
        self.width, self.height, self.fps = width, height, fps
        self.frame_bytes = width * height * 2

    def read(self):
        raise NotImplementedError

    def close(self):
        pass


class TestPattern(Source):
    """A moving grid with a scanline and corner markers: the pipeline runs with no compositor,
    no permissions and no ffmpeg, which is also what CI uses."""

    name = "test pattern"
    detail = "generated here, no capture needed"

    def __init__(self, width, height, fps, frames=8):
        super().__init__(width, height, fps)
        self.frames = [self._build(i, frames) for i in range(frames)]
        self.index = 0
        self.next_t = time.monotonic()

    def _build(self, phase, total):
        w, h = self.width, self.height
        frame = bytearray(w * h * 2)
        bar = (phase * w // total) % w
        for y in range(h):
            shade = 16 + (y * 96 // max(1, h - 1))
            base = shade << 8 | shade << 3       # dark blue-grey, RGB565
            row = bytearray(struct.pack("<H", base) * w)
            for x in range(0, w, 32):            # grid
                row[x * 2] ^= 0x0C
                row[x * 2 + 1] ^= 0x0C
            band = max(2, w // 48)
            for x in range(bar, min(w, bar + band)):
                row[x * 2:x * 2 + 2] = struct.pack("<H", 0x07E0)   # accent green
            frame[y * w * 2:(y + 1) * w * 2] = row
        # corner markers, so a wrong size or a flipped image is obvious on the Vita
        for (cx, cy, colour) in ((0, 0, 0xF800), (w - 8, 0, 0x07E0), (0, h - 8, 0x001F), (w - 8, h - 8, 0xFFFF)):
            for y in range(cy, min(h, cy + 8)):
                for x in range(cx, min(w, cx + 8)):
                    frame[(y * w + x) * 2:(y * w + x) * 2 + 2] = struct.pack("<H", colour)
        return bytes(frame)

    def read(self):
        frame = self.frames[self.index % len(self.frames)]
        self.index += 1
        now = time.monotonic()
        wait = self.next_t - now
        if wait > 0:
            time.sleep(min(wait, 1.0 / max(1, self.fps)))
        self.next_t = max(self.next_t + 1.0 / max(1, self.fps), time.monotonic())
        return frame


class ProcessSource(Source):
    """A helper process (ffmpeg, gst-launch) writes raw RGB565 frames to its stdout. With
    first_frame_s, the first frame must arrive in time or the source counts as failed (a
    PipeWire stream that does not exist just waits forever)."""

    def __init__(self, cmd, width, height, fps, name, detail="", first_frame_s=0):
        super().__init__(width, height, fps)
        self.name, self.detail = name, detail
        self.command = cmd
        self.first = None
        try:
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        except OSError as exc:
            raise MirrorError("error", "%s could not start: %s" % (cmd[0], exc))
        time.sleep(0.15)
        if self.proc.poll() is not None:
            raise MirrorError("error", "%s exited immediately (%s)" % (os.path.basename(cmd[0]), " ".join(cmd)))
        if first_frame_s:
            import select
            end = time.monotonic() + first_frame_s
            while True:
                left = end - time.monotonic()
                ready = select.select([self.proc.stdout], [], [], max(0, left))[0] if left > 0 else []
                if ready:
                    try:
                        self.first = self._read_exact()
                    except EOFError:
                        self.close()
                        raise MirrorError("error", "%s ended before the first frame" % name)
                    break
                if left <= 0 or self.proc.poll() is not None:
                    self.close()
                    raise MirrorError("error", "%s: no frame within %.0f s" % (name, first_frame_s))
        # gamescope's PipeWire stream only sends a frame when the screen changes. A reader thread
        # keeps the newest frame and read() repeats it at the target rate, so the Vita keeps getting
        # data (its link watchdog is 500 ms) and the Vita's input keeps being polled on a still screen.
        self.cond = threading.Condition()
        self.latest, self.seq, self.ended = self.first, 0, False
        self.last_seq, self.next_t = -1, time.monotonic()
        self.reader = threading.Thread(target=self._reader, daemon=True, name="mirror-capture")
        self.reader.start()

    def _reader(self):
        while True:
            try:
                frame = self._read_exact()
            except (EOFError, OSError, ValueError):
                with self.cond:
                    self.ended = True; self.cond.notify_all()
                return
            with self.cond:
                self.latest, self.seq = frame, self.seq + 1
                self.cond.notify_all()

    def _read_exact(self):
        """A pipe returns short reads, so keep asking until a whole frame has arrived."""
        parts, got = [], 0
        while got < self.frame_bytes:
            piece = self.proc.stdout.read(self.frame_bytes - got)
            if not piece:
                raise EOFError("capture ended")
            parts.append(piece)
            got += len(piece)
        return b"".join(parts)

    def read(self):
        """The newest frame, at most fps times a second; the last one again on a still screen."""
        period = 1.0 / max(1, self.fps)
        with self.cond:
            deadline = max(self.next_t, time.monotonic())
            while self.seq == self.last_seq and not self.ended:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self.cond.wait(left)
            if self.ended and self.seq == self.last_seq:
                raise EOFError("capture ended")
            if self.latest is None:
                self.cond.wait(period)
                if self.latest is None:
                    if self.ended:
                        raise EOFError("capture ended")
                    return None
            self.last_seq = self.seq
            self.next_t = max(self.next_t + period, time.monotonic())
            return self.latest

    def close(self):
        try:
            self.proc.terminate()
            self.proc.wait(timeout=1.0)
        except (OSError, subprocess.TimeoutExpired):
            try:
                self.proc.kill()
            except OSError:
                pass


class FFmpeg(ProcessSource):
    """ffmpeg does capture, scaling and RGB565 conversion, so this process never touches a pixel."""

    def __init__(self, executable, width, height, fps, args, filters, name, detail=""):
        cmd = [executable, "-hide_banner", "-loglevel", "error", "-nostdin"]
        cmd += args
        if filters:
            cmd += ["-vf", filters]
        cmd += ["-r", str(fps), "-pix_fmt", "rgb565le", "-f", "rawvideo", "pipe:1"]
        super().__init__(cmd, width, height, fps, name, detail)


def pipewire_command(executable, width, height, fps, target="gamescope"):
    """Steam Game Mode: gamescope publishes the composited screen as the PipeWire video node
    "gamescope". GStreamer reads it (no /dev/dri rights, no X11) and outputs RGB16, which is
    RGB565 in native (little-endian) order, the same bytes as ffmpeg's rgb565le."""
    return [executable, "-q", "pipewiresrc", "target-object=%s" % target, "do-timestamp=true", "!",
            "videoconvert", "!", "videoscale", "!", "videorate", "!",
            "video/x-raw,format=RGB16,width=%d,height=%d,framerate=%d/1" % (width, height, fps), "!",
            "fdsink", "fd=1", "sync=false"]


def _pipewire_source(width, height, fps):
    gst = os.environ.get("MIRROR_GST", "") or shutil_which("gst-launch-1.0")
    if not gst:
        raise MirrorError("error", "gst-launch-1.0 not found")
    target = os.environ.get("MIRROR_PW_TARGET", "gamescope")
    return ProcessSource(pipewire_command(gst, width, height, fps, target), width, height, fps, "pipewire",
                         "PipeWire node %s (Game Mode screen), %dx%d" % (target, width, height),
                         first_frame_s=float(os.environ.get("MIRROR_FIRST_FRAME_S", "5")))


def open_source(mode, width, height, fps, display=":0"):
    """(source, notes). Falls back to the test pattern with the reason kept for the UI."""
    notes = []
    if mode in ("auto", "pipewire"):
        try:
            return _pipewire_source(width, height, fps), notes
        except MirrorError as exc:
            notes.append("pipewire: %s" % exc)
    have_ffmpeg = bool(os.environ.get("MIRROR_FFMPEG")) or bool(shutil_which("ffmpeg"))
    ffmpeg = os.environ.get("MIRROR_FFMPEG", "ffmpeg")
    if mode in ("auto", "kmsgrab"):
        if not have_ffmpeg:
            notes.append("ffmpeg not found")
        else:
            try:
                return _ffmpeg_source(ffmpeg, "kmsgrab", width, height, fps, display), notes
            except MirrorError as exc:
                notes.append("kmsgrab: %s" % exc)
    if mode in ("auto", "x11grab"):
        if not have_ffmpeg:
            notes.append("ffmpeg not found")
        else:
            try:
                return _ffmpeg_source(ffmpeg, "x11grab", width, height, fps, display), notes
            except MirrorError as exc:
                notes.append("x11grab: %s" % exc)
    if mode not in ("auto", "test", "pipewire", "kmsgrab", "x11grab"):
        notes.append("unknown source %r" % mode)
    return TestPattern(width, height, fps), notes


def shutil_which(name):
    for directory in os.environ.get("PATH", "/usr/bin:/bin").split(os.pathsep):
        path = os.path.join(directory, name)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def _ffmpeg_source(executable, kind, width, height, fps, display):
    scale = "scale=%d:%d:flags=fast_bilinear" % (width, height)
    if kind == "kmsgrab":
        args = ["-f", "kmsgrab", "-i", "/dev/dri/card0"]
        filters = "hwdownload,format=bgr0," + scale
        detail = "whole screen (DRM), %dx%d" % (width, height)
    else:
        args = ["-f", "x11grab", "-framerate", str(fps), "-i", display]
        filters = scale
        detail = "X11 display %s, %dx%d" % (display, width, height)
    return FFmpeg(executable, width, height, fps, args, filters, kind, detail)


# ------------------------------------------------------------------ USB link
class MirrorLink:
    """Owns interface 4 at alternate setting 1: RGB565 frames out, SceCtrl state in."""

    def __init__(self, chunks=8, log=None, timeout_ms=200):
        self.chunks, self.log, self.timeout_ms = chunks, log or (lambda m: None), timeout_ms
        self.dev = self.ep = self.intf = None
        self.sent_frames = self.sent_bytes = self.errors = 0
        self.last_frame = 0
        self.writes = []

    def open(self):
        import usb.core
        import usb.util
        import vitalink_usbinput as usbin

        with usbin.USB_LOCK:
            if usbin.find_libusb() is None:
                raise MirrorError("error", "libusb-1.0 not found")
            dev = usb.core.find(idVendor=VID, idProduct=PID, backend=usbin.get_backend())
        if dev is None:
            raise MirrorError("no-device", "no Vita on USB (054c:1337)")
        bcd = int(getattr(dev, "bcdDevice", 0) or 0)
        if bcd < BCD_MIRROR:
            raise MirrorError("no-mirror", "plugin advertises 0x%04x: it cannot receive frames "
                                           "(build it with VITALINK_MIRROR=1)" % bcd)
        with usbin.USB_LOCK:
            try:
                cfg = dev.get_active_configuration()
                intf = usb.util.find_descriptor(cfg, bInterfaceClass=IF_CLASS,
                                                bInterfaceSubClass=IF_SUBCLASS,
                                                bInterfaceProtocol=IF_PROTOCOL)
                if intf is None:
                    raise MirrorError("no-mirror", "the vendor interface is missing (stock vitastream?)")
                usb.util.claim_interface(dev, intf.bInterfaceNumber)
                dev.set_interface_altsetting(interface=intf.bInterfaceNumber,
                                             alternate_setting=ALT_MIRROR)
                alt = usb.util.find_descriptor(dev.get_active_configuration(),
                                               bInterfaceNumber=intf.bInterfaceNumber,
                                               bAlternateSetting=ALT_MIRROR)
                if alt is None:
                    raise MirrorError("no-mirror", "alternate setting %d is not offered" % ALT_MIRROR)
                ep = usb.util.find_descriptor(alt, custom_match=lambda e:
                                              usb.util.endpoint_direction(e.bEndpointAddress) ==
                                              usb.util.ENDPOINT_OUT)
            except usb.core.USBError as exc:
                usb.util.dispose_resources(dev)
                if exc.errno in (errno.EACCES, errno.EPERM):
                    raise MirrorError("no-permission", "no permission for the Vita's USB device (udev rule)")
                if exc.errno == errno.EBUSY:
                    raise MirrorError("busy", "the Vita's vendor interface is busy (close Vita Link)")
                raise MirrorError("error", "USB error: %s" % exc)
        self.dev, self.intf, self.ep = dev, intf, ep
        self.log("mirror: interface %d alt %d, endpoint 0x%02x (%s, %d B)" % (
            intf.bInterfaceNumber, ALT_MIRROR, ep.bEndpointAddress,
            {2: "bulk", 3: "interrupt"}.get(usb.util.endpoint_type(ep.bmAttributes), "?"),
            ep.wMaxPacketSize))

    def send_frame(self, frame, frame_id):
        if self.ep is None:
            raise MirrorError("no-device", "link closed")
        import vitalink_usbinput as usbin

        total = 0
        t0 = time.monotonic()
        for record in frame_records(frame, frame_id, self.chunks):
            with usbin.USB_LOCK:
                written = self.ep.write(record, timeout=self.timeout_ms)
            if written != len(record):
                raise MirrorError("error", "short write %d/%d" % (written, len(record)))
            total += written
        self.writes.append((t0, (time.monotonic() - t0) * 1000, total))
        del self.writes[:-240]
        self.sent_frames += 1
        self.sent_bytes += total
        self.last_frame = frame_id
        return total

    def poll_input(self):
        if self.dev is None:
            return None
        import vitalink_usbinput as usbin

        try:
            with usbin.USB_LOCK:
                # vendor, device-to-host, interface recipient: wIndex names interface 4
                data = self.dev.ctrl_transfer(0xC1, REQ_INPUT, 0, INTERFACE, INPUT_SIZE,
                                              timeout=min(self.timeout_ms, 60))
        except Exception as exc:
            self.errors += 1
            raise MirrorError("error", "input request failed: %s" % exc)
        return parse_input(data)

    def close(self):
        import usb.util
        import vitalink_usbinput as usbin

        dev, intf = self.dev, self.intf
        self.dev = self.ep = self.intf = None
        if dev is None:
            return
        with usbin.USB_LOCK:
            try:
                dev.set_interface_altsetting(interface=intf.bInterfaceNumber, alternate_setting=0)
            except Exception:
                pass
            try:
                usb.util.release_interface(dev, intf.bInterfaceNumber)
            except Exception:
                pass
            try:
                usb.util.dispose_resources(dev)
            except Exception:
                pass


class NullLink:
    """--dry-run: everything but the USB write, with the same accounting."""

    def __init__(self, chunks=8, log=None):
        self.chunks = chunks
        self.sent_frames = self.sent_bytes = self.errors = 0
        self.last_frame = 0
        self.writes = []

    def open(self):
        pass

    def send_frame(self, frame, frame_id):
        t0 = time.monotonic()
        total = 0
        for record in frame_records(frame, frame_id, self.chunks):
            total += len(record)
        self.writes.append((t0, (time.monotonic() - t0) * 1000, total))
        del self.writes[:-240]
        self.sent_frames += 1
        self.sent_bytes += total
        self.last_frame = frame_id
        return total

    def poll_input(self):
        return None

    def close(self):
        pass


# ------------------------------------------------------------------ virtual gamepad
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
SYN_REPORT = 0
ABS_X, ABS_Y, ABS_Z, ABS_RX, ABS_RY, ABS_RZ = 0, 1, 2, 3, 4, 5
ABS_HAT0X, ABS_HAT0Y = 16, 17
BTN_SOUTH, BTN_EAST, BTN_NORTH, BTN_WEST = 0x130, 0x131, 0x133, 0x134
BTN_TL, BTN_TR, BTN_SELECT, BTN_START = 0x136, 0x137, 0x13A, 0x13B
BTN_MODE, BTN_THUMBL, BTN_THUMBR = 0x13C, 0x13D, 0x13E

BUTTON_KEYS = {0x4000: BTN_SOUTH, 0x2000: BTN_EAST, 0x8000: BTN_WEST, 0x1000: BTN_NORTH,
               0x400: BTN_TL, 0x800: BTN_TR, 0x8: BTN_START, 0x1: BTN_SELECT,
               0x10000: BTN_MODE, 0x2: BTN_THUMBL, 0x4: BTN_THUMBR}
TRIGGER_AXES = {0x100: ABS_Z, 0x200: ABS_RZ}
STICK_BITS = ((0x10, ABS_HAT0Y, -1), (0x40, ABS_HAT0Y, 1),
              (0x80, ABS_HAT0X, -1), (0x20, ABS_HAT0X, 1))


def stick_axis(value):
    """Vita 0..255 -> evdev -32768..32767, with 128 at the centre."""
    value = max(0, min(255, int(value)))
    if value <= 128:
        return (value - 128) * 256
    return (value - 128) * 32767 // 127


def pad_values(state):
    """The controller state the kernel should see, as {(type, code): value}."""
    values = {}
    buttons = int(state.get("buttons", 0)) if state else 0
    for bit, code in BUTTON_KEYS.items():
        values[(EV_KEY, code)] = 1 if buttons & bit else 0
    for bit, code in TRIGGER_AXES.items():
        values[(EV_ABS, code)] = 255 if buttons & bit else 0
    hat_x = hat_y = 0
    for bit, code, direction in STICK_BITS:
        if buttons & bit:
            if code == ABS_HAT0X:
                hat_x = direction
            else:
                hat_y = direction
    values[(EV_ABS, ABS_HAT0X)] = hat_x
    values[(EV_ABS, ABS_HAT0Y)] = hat_y
    left = (state or {}).get("left", (128, 128))
    right = (state or {}).get("right", (128, 128))
    values[(EV_ABS, ABS_X)] = stick_axis(left[0])
    values[(EV_ABS, ABS_Y)] = stick_axis(left[1])
    values[(EV_ABS, ABS_RX)] = stick_axis(right[0])
    values[(EV_ABS, ABS_RY)] = stick_axis(right[1])
    return values


def pad_events(state, previous=None):
    """(events, current) - only what changed, ending with one SYN_REPORT."""
    current = pad_values(state)
    previous = previous or {}
    events = []
    for key, value in current.items():
        if previous.get(key, None) != value:
            events.append((key[0], key[1], value))
    if events:
        events.append((EV_SYN, SYN_REPORT, 0))
    return events, current


class _UinputInputId(ctypes.Structure):
    _fields_ = [("bustype", ctypes.c_uint16), ("vendor", ctypes.c_uint16),
                ("product", ctypes.c_uint16), ("version", ctypes.c_uint16)]


class _UinputSetup(ctypes.Structure):
    _fields_ = [("id", _UinputInputId), ("name", ctypes.c_char * 80),
                ("ff_effects_max", ctypes.c_uint32)]


class VirtualPad:
    """A uinput gamepad, so the game reads the Vita's controls as a normal controller."""

    _Setup = _UinputSetup
    UI_DEV_CREATE = 0x5501
    UI_DEV_DESTROY = 0x5502
    UI_DEV_SETUP = 0x405C5503
    UI_SET_EVBIT = 0x40045564
    UI_SET_KEYBIT = 0x40045565
    UI_SET_ABSBIT = 0x40045567

    def __init__(self, name=b"Vita Link Mirror", log=None):
        self.fd = None
        self.previous = {}
        try:
            self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        except OSError as exc:
            raise MirrorError("no-pad", "cannot open /dev/uinput: %s" % exc.strerror)
        try:
            self._configure(name)
        except OSError as exc:
            self.close()
            raise MirrorError("no-pad", "uinput setup failed: %s" % exc)

    def _ioctl(self, request, value):
        """UI_SET_EVBIT/KEYBIT/ABSBIT take the number itself as the ioctl argument (like
        python-evdev). Passing a packed buffer hands the kernel a pointer: EINVAL on the Deck."""
        import fcntl
        fcntl.ioctl(self.fd, request, int(value))

    def _configure(self, name):
        self._ioctl(self.UI_SET_EVBIT, EV_KEY)
        self._ioctl(self.UI_SET_EVBIT, EV_ABS)
        for code in sorted(set(list(BUTTON_KEYS.values()) + [BTN_MODE])):
            self._ioctl(self.UI_SET_KEYBIT, code)
        for code in (ABS_X, ABS_Y, ABS_RX, ABS_RY):
            self._ioctl(self.UI_SET_ABSBIT, code)
            self._absinfo(code, -32768, 32767)
        for code in (ABS_Z, ABS_RZ):
            self._ioctl(self.UI_SET_ABSBIT, code)
            self._absinfo(code, 0, 255)
        for code in (ABS_HAT0X, ABS_HAT0Y):
            self._ioctl(self.UI_SET_ABSBIT, code)
            self._absinfo(code, -1, 1)
        setup = self._Setup()
        setup.id.bustype, setup.id.vendor, setup.id.product, setup.id.version = 3, 0x054C, 0x1337, 1
        setup.name = name[:79]
        import fcntl
        fcntl.ioctl(self.fd, self.UI_DEV_SETUP, setup)
        fcntl.ioctl(self.fd, self.UI_DEV_CREATE, 0)

    def _absinfo(self, code, minimum, maximum):
        import fcntl
        # struct uinput_abs_setup: __u16 code, 2 bytes padding, struct input_absinfo
        # (value, minimum, maximum, fuzz, flat, resolution) - all __s32.
        fcntl.ioctl(self.fd, 0x401C5504,
                    struct.pack("HHiiiiii", code, 0, 0, minimum, maximum, 0, 0, 0))

    def apply(self, state):
        events, self.previous = pad_events(state, self.previous)
        for kind, code, value in events:
            os.write(self.fd, struct.pack("llHHi", 0, 0, kind, code, value))
        return len(events)

    def close(self):
        if self.fd is None:
            return
        try:
            import fcntl
            fcntl.ioctl(self.fd, self.UI_DEV_DESTROY, 0)
        except OSError:
            pass
        try:
            os.close(self.fd)
        finally:
            self.fd = None


# ------------------------------------------------------------------ statistics
class Stats:
    def __init__(self, window=2.0):
        self.window = window
        self.frames_at = []
        self.fps = 0.0
        self.mbps = 0.0
        self.latency_ms = None
        self.dropped = 0

    def frame(self, now, size):
        self.frames_at.append((now, size))
        del self.frames_at[:-600]

    def update(self, link=None, input_state=None, frame_id=None):
        now = time.monotonic()
        recent = [(t, s) for t, s in self.frames_at if now - t <= self.window]
        if recent:
            span = max(0.001, now - recent[0][0])
            self.fps = len(recent) / span if len(recent) > 1 else 0.0
            self.mbps = sum(s for _, s in recent) * 8 / span / 1e6
        if input_state is not None and frame_id is not None:
            behind = (frame_id - input_state["frame"]) & 0xFFFF
            if behind < 300:      # ignore the wrap-around and stale replies
                self.latency_ms = behind * (1000.0 / max(1.0, self.fps or 30.0))
            if not input_state.get("alive"):
                self.dropped += 1


# ------------------------------------------------------------------ the window
class MirrorUI:
    """The whole interface: a setup card while it connects, then the live preview and its HUD."""

    W, H = 1280, 800

    def __init__(self, preview=True, fullscreen=False):
        import sdl2
        from vitalink_app import draw_text
        self.sdl2, self.draw_text = sdl2, draw_text
        sdl2.SDL_SetHint(sdl2.SDL_HINT_TOUCH_MOUSE_EVENTS, b"0")
        if sdl2.SDL_Init(sdl2.SDL_INIT_VIDEO) != 0:
            raise MirrorError("error", "SDL init failed: %s" % sdl2.SDL_GetError().decode())
        flags = sdl2.SDL_WINDOW_RESIZABLE | sdl2.SDL_WINDOW_ALLOW_HIGHDPI
        if fullscreen:
            flags |= sdl2.SDL_WINDOW_FULLSCREEN_DESKTOP
        self.win = sdl2.SDL_CreateWindow(b"Vita Link Mirror", sdl2.SDL_WINDOWPOS_CENTERED,
                                         sdl2.SDL_WINDOWPOS_CENTERED, self.W, self.H, flags)
        self.ren = sdl2.SDL_CreateRenderer(self.win, -1, sdl2.SDL_RENDERER_ACCELERATED) \
            or sdl2.SDL_CreateRenderer(self.win, -1, 0)
        sdl2.SDL_SetRenderDrawBlendMode(self.ren, sdl2.SDL_BLENDMODE_BLEND)
        self.preview = preview
        self.tex = None
        self.tex_size = None
        self.running = True

    # -- primitives
    def _fill(self, x, y, w, h, colour, alpha=255):
        sdl2 = self.sdl2
        sdl2.SDL_SetRenderDrawColor(self.ren, colour[0], colour[1], colour[2], alpha)
        sdl2.SDL_RenderFillRect(self.ren, sdl2.SDL_Rect(int(x), int(y), int(w), int(h)))

    def _text(self, x, y, text, scale=3, colour=TEXT):
        self.draw_text(self.ren, int(x), int(y), text, scale, colour)

    def _card(self, x, y, w, h):
        self._fill(x, y, w, h, PANEL)
        self._fill(x, y, 4, h, ACCENT)
        self._fill(x, y + h - 1, w, 1, LINE)

    def _dot(self, x, y, colour, size=10):
        self._fill(x, y, size, size, colour)

    def _pill(self, x, y, text, colour, scale=2):
        width = len(text) * 4 * scale + 16
        self._fill(x, y, width, 8 * scale + 8, colour, 60)
        self._fill(x, y, 3, 8 * scale + 8, colour)
        self._text(x + 10, y + 4, text, scale, colour)
        return width

    def _background(self):
        self._fill(0, 0, self.W, self.H, BG)
        for y in range(0, self.H, 32):
            self._fill(0, y, self.W, 1, (18, 26, 34))
        self._fill(0, 0, self.W, 4, ACCENT)

    # -- screens
    def draw_setup(self, statuses, message="", message_colour=None, footer="F1 HIDE HINTS   ESC QUIT"):
        self._background()
        self._text(60, 54, "VITA LINK", 7, TEXT)
        self._text(60 + 9 * 4 * 7 + 18, 54, "MIRROR", 7, ACCENT)
        self._text(62, 54 + 7 * 8 + 10, "YOUR DECK, ON YOUR VITA, OVER ONE CABLE", 2, MUTED)
        if message:
            self._pill(60, 150, message, message_colour or AMBER, 2)
            y = 200
        else:
            y = 150
        self._card(60, y, self.W - 120, 60 + len(statuses) * 68)
        for index, status in enumerate(statuses):
            top = y + 30 + index * 68
            ok = status.get("ok")
            colour = ACCENT if ok else (AMBER if ok is None else DANGER)
            self._dot(92, top + 6, colour, 12)
            self._text(120, top, status["label"], 3, TEXT)
            self._text(120, top + 28, status.get("detail", ""), 2, MUTED)
            if status.get("hint"):
                self._text(120 + 46 * 4, top + 28, status["hint"], 2, colour)
        self._text(60, self.H - 96, "SELECT+D-PAD UP ON THE VITA CHANGES NOTHING - THE DECK DRIVES THIS SESSION", 2, MUTED)
        self._text(60, self.H - 60, footer, 2, MUTED)
        self._text(self.W - 60 - len("V" + VERSION) * 8, self.H - 60, "V" + VERSION, 2, LINE)

    def draw_session(self, frame, width, height, stats, statuses, message=""):
        self._background()
        if self.preview and frame is not None:
            self._texture(frame, width, height)
            dst = self._preview_rect(width, height)
            self._fill(dst[0] - 2, dst[1] - 2, dst[2] + 4, dst[3] + 4, LINE)
            self.sdl2.SDL_RenderCopy(self.ren, self.tex, None, self.sdl2.SDL_Rect(*dst))
        else:
            self._text(self.W // 2 - 22 * 12, self.H // 2 - 40, "PREVIEW OFF", 4, MUTED)
        self._pill(40, 30, "LIVE", ACCENT, 2)
        self._text(40 + 16 + 4 * 4 * 2 + 12, 34, "DECK -> VITA  %DX%d" % (width, height), 2, MUTED)
        if message:
            self._pill(40, 76, message, AMBER, 2)
        # stats card, top right
        card_w, card_h = 300, 176
        x = self.W - card_w - 40
        self._card(x, 30, card_w, card_h)
        rows = (("FPS", "%.0f" % stats.fps), ("MEGABIT/S", "%.1f" % stats.mbps),
                ("LATENCY", "--" if stats.latency_ms is None else "%.0f MS" % stats.latency_ms),
                ("DROPS", "%d" % stats.dropped))
        for index, (label, value) in enumerate(rows):
            top = 56 + index * 36
            self._text(x + 24, top, label, 2, MUTED)
            self._text(x + card_w - 24 - len(value) * 8 * 2, top, value, 2, TEXT)
        # status strip, bottom
        y = self.H - 96
        self._fill(40, y - 10, self.W - 80, 1, LINE)
        for index, status in enumerate(statuses):
            ok = status.get("ok")
            colour = ACCENT if ok else (AMBER if ok is None else DANGER)
            self._dot(44 + index * 300, y + 6, colour, 10)
            self._text(44 + index * 300 + 20, y, status["label"], 2, TEXT)
            self._text(44 + index * 300 + 20, y + 24, status.get("detail", ""), 2, MUTED)
        self._text(40, self.H - 40, "ESC QUIT   F2 PREVIEW", 2, MUTED)

    def _preview_rect(self, width, height):
        max_w, max_h = self.W - 160, self.H - 260
        scale = min(max_w / width, max_h / height)
        dw, dh = int(width * scale), int(height * scale)
        return ((self.W - dw) // 2, 140 + (max_h - dh) // 2, dw, dh)

    def _texture(self, frame, width, height):
        sdl2 = self.sdl2
        if self.tex is None or self.tex_size != (width, height):
            if self.tex:
                sdl2.SDL_DestroyTexture(self.tex)
            self.tex = sdl2.SDL_CreateTexture(self.ren, sdl2.SDL_PIXELFORMAT_RGB565,
                                              sdl2.SDL_TEXTUREACCESS_STREAMING, width, height)
            sdl2.SDL_SetTextureScaleMode(self.tex, sdl2.SDL_ScaleModeLinear)
            self.tex_size = (width, height)
        sdl2.SDL_UpdateTexture(self.tex, None, ctypes.c_char_p(frame), width * 2)

    def present(self):
        self.sdl2.SDL_RenderPresent(self.ren)

    def poll(self):
        sdl2 = self.sdl2
        event = sdl2.SDL_Event()
        while sdl2.SDL_PollEvent(ctypes.byref(event)):
            if event.type == sdl2.SDL_QUIT:
                self.running = False
            elif event.type == sdl2.SDL_KEYDOWN:
                key = event.key.keysym.sym
                if key == sdl2.SDLK_ESCAPE:
                    self.running = False
                elif key == sdl2.SDLK_F2:
                    self.preview = not self.preview
        return self.running

    def close(self):
        if self.tex:
            self.sdl2.SDL_DestroyTexture(self.tex)
            self.tex = None
        self.sdl2.SDL_DestroyRenderer(self.ren)
        self.sdl2.SDL_DestroyWindow(self.win)
        self.sdl2.SDL_Quit()


# ------------------------------------------------------------------ session
def statuses(vita=None, plugin=None, source=None, pad=None):
    return [
        {"label": "VITA", "ok": vita.get("ok") if vita else None,
         "detail": vita.get("detail", "not connected") if vita else "waiting",
         "hint": vita.get("hint", "") if vita else ""},
        {"label": "PLUGIN", "ok": plugin.get("ok") if plugin else None,
         "detail": plugin.get("detail", "unknown") if plugin else "waiting",
         "hint": plugin.get("hint", "") if plugin else ""},
        {"label": "CAPTURE", "ok": source.get("ok") if source else None,
         "detail": source.get("detail", "not started") if source else "waiting",
         "hint": source.get("hint", "") if source else ""},
        {"label": "CONTROLS", "ok": pad.get("ok") if pad else None,
         "detail": pad.get("detail", "not started") if pad else "waiting",
         "hint": pad.get("hint", "") if pad else ""},
    ]


UNPLUG_S = 3.0            # worker: this long without a successful frame write = Vita gone
VITA_STOP_BUTTONS = 0x1 | 0x8   # SceCtrl SELECT | START
VITA_STOP_HOLD_S = 2.0


def write_status(path, text):
    """One line for Vita Link (which waits for it before closing its window): starting /
    running <detail> / failed <reason> / stopped <reason>."""
    if not path:
        return
    try:
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            f.write(text.strip() + "\n")
        os.replace(tmp, path)
    except OSError:
        pass


def vita_bcd():
    """bcdDevice of the Vita on USB (0x0102 = Mirror build), or None when there is no Vita / no libusb."""
    try:
        import usb.core
        import usb.util
        import vitalink_usbinput as usbin
        with usbin.USB_LOCK:
            if usbin.find_libusb() is None:
                return None
            dev = usb.core.find(idVendor=VID, idProduct=PID, backend=usbin.get_backend())
        if dev is None:
            return None
        bcd = int(getattr(dev, "bcdDevice", 0) or 0)
        try:
            usb.util.dispose_resources(dev)
        except Exception:
            pass
        return bcd
    except Exception:
        return None


def vita_stop_held(state, now, hold):
    """True once the Vita has held SELECT+START for VITA_STOP_HOLD_S (hold keeps the start time)."""
    pressed = bool(state) and (state.get("buttons", 0) & VITA_STOP_BUTTONS) == VITA_STOP_BUTTONS
    if not pressed:
        hold.pop("t", None)
        return False
    hold.setdefault("t", now)
    return now - hold["t"] >= VITA_STOP_HOLD_S


def run(args):
    log = (lambda message: print(message, flush=True))
    source_state = {"ok": None, "detail": "starting", "hint": ""}
    pad_state = {"ok": None, "detail": "starting", "hint": ""}
    vita_state = {"ok": None, "detail": "looking for the Vita", "hint": ""}
    plugin_state = {"ok": None, "detail": "unknown", "hint": ""}

    source = None
    pad = None
    link = None
    if args.preview and not args.headless:
        ui = MirrorUI(preview=True, fullscreen=args.fullscreen)
    else:
        ui = None
    stats = Stats()
    frame_id = 0
    started = time.monotonic()
    next_input = 0.0
    message = ""
    input_state = None
    code = 0

    status = getattr(args, "status_file", None)
    write_status(status, "starting")
    try:
        source, notes = open_source(args.source, args.width, args.height, args.fps, args.display)
        source_state = {"ok": True, "detail": "%s, %dx%d @ %d" % (source.name, args.width, args.height, args.fps),
                        "hint": notes[0] if notes else ""}
        log("mirror: capture %s (%s)" % (source.name, source.detail))
        for note in notes:
            log("mirror: capture fallback: %s" % note)

        if not args.no_pad:
            try:
                pad = VirtualPad(log=log)
                pad_state = {"ok": True, "detail": "virtual gamepad created", "hint": ""}
            except MirrorError as exc:
                pad_state = {"ok": False, "detail": str(exc),
                             "hint": "add a /dev/uinput udev rule or run with --no-pad"}
                log("mirror: %s" % exc)

        link = NullLink(args.chunks, log) if args.dry_run else MirrorLink(args.chunks, log, args.timeout_ms)
        try:
            link.open()
            vita_state = {"ok": True, "detail": "Vita at interface %d, alt %d" % (INTERFACE, ALT_MIRROR), "hint": ""}
            plugin_state = {"ok": True, "detail": "mirror-capable plugin (0x%04x)" % BCD_MIRROR, "hint": ""}
        except MirrorError as exc:
            target = vita_state if exc.reason in ("no-device", "no-permission", "busy") else plugin_state
            target.update({"ok": False, "detail": str(exc),
                           "hint": "build the plugin with VITALINK_MIRROR=1" if exc.reason == "no-mirror" else ""})
            log("mirror: %s" % exc)
            if not args.dry_run:
                code = 2
                write_status(status, "failed %s" % exc)
                return _idle(ui, args, statuses(vita_state, plugin_state, source_state, pad_state), str(exc))

        write_status(status, "running %s%s" % (source.name, "" if pad is not None else " (no virtual pad: %s)" % pad_state["detail"]))
        next_stats = next_log = time.monotonic() + 0.5
        frame = None
        write_fail_since = None
        hold = {}
        while True:
            now = time.monotonic()
            if ui is not None and not ui.poll():
                break
            if args.duration and now - started > args.duration:
                break
            try:
                frame = source.read()
            except EOFError:
                source_state = {"ok": False, "detail": "capture ended", "hint": "restart the capture"}
                break
            if frame:
                try:
                    link.send_frame(frame, frame_id)
                    write_fail_since = None
                except Exception as exc:          # USBError / MirrorError: Vita unplugged or link down
                    write_fail_since = write_fail_since or now
                    message = str(exc)[:48]
                    if args.exit_on_unplug and now - write_fail_since > UNPLUG_S:
                        log("mirror: the Vita stopped taking frames for %.0f s (%s): stopping" % (UNPLUG_S, exc))
                        code = 3
                        break
                    time.sleep(0.05)
                else:
                    stats.frame(time.monotonic(), len(frame))
                    frame_id = (frame_id + 1) & 0xFFFF
            if now >= next_input and not isinstance(link, NullLink):
                next_input = now + args.input_ms / 1000.0
                try:
                    input_state = link.poll_input()
                    message = "" if input_state and input_state.get("alive") else message
                except MirrorError as exc:
                    input_state = None
                    message = str(exc)[:48]
                if input_state is not None and pad is not None:
                    pad.apply(input_state)
                if args.exit_on_unplug and vita_stop_held(input_state, now, hold):
                    log("mirror: SELECT+START held on the Vita: stopping")
                    break
            if now >= next_stats:
                next_stats = now + 0.5
                stats.update(link, input_state, frame_id)
            if ui is not None:
                rows = statuses(vita_state, plugin_state, source_state, pad_state)
                if frame is not None and link.sent_frames:
                    ui.draw_session(frame, args.width, args.height, stats, rows, message)
                else:
                    ui.draw_setup(rows, message)
                ui.present()
            elif now >= next_log:
                next_log = now + 1.0
                print("mirror: %d frames, %.0f fps, %.1f Mbit/s, latency %s" % (
                    link.sent_frames, stats.fps, stats.mbps,
                    "--" if stats.latency_ms is None else "%.0f ms" % stats.latency_ms), flush=True)
        return code
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        write_status(status, "failed %s" % exc)
        raise
    finally:
        if code != 2:
            write_status(status, "stopped (code %d)" % code)
        if ui is not None:
            ui.close()
        if pad is not None:
            pad.close()
        if link is not None:
            link.close()
        if source is not None:
            source.close()


def _idle(ui, args, rows, message):
    """Show the failure screen until the user quits (or a duration expires)."""
    if ui is None:
        print("mirror: %s" % message, flush=True)
        return 2
    started = time.monotonic()
    while ui.poll():
        ui.draw_setup(rows, message.upper(), DANGER)
        ui.present()
        if args.duration and time.monotonic() - started > args.duration:
            break
        time.sleep(0.05)
    return 2


def main(argv=None):
    parser = argparse.ArgumentParser(description="Vita Link Mirror: the Deck's screen on the Vita")
    parser.add_argument("--size", default="480x272", help="frame size sent to the Vita (default 480x272)")
    parser.add_argument("--fps", type=int, default=30, help="frames per second (default 30)")
    parser.add_argument("--chunks", type=int, default=8, help="protocol chunks per frame (default 8)")
    parser.add_argument("--source", default="auto", choices=("auto", "pipewire", "kmsgrab", "x11grab", "test"),
                        help="where the screen comes from; falls back to a test pattern")
    parser.add_argument("--display", default=os.environ.get("DISPLAY", ":0"), help="X11 display for x11grab")
    parser.add_argument("--input-ms", type=int, default=20, help="how often to read the Vita's controls")
    parser.add_argument("--timeout-ms", type=int, default=200, help="USB write timeout")
    parser.add_argument("--no-pad", action="store_true", help="do not create a virtual gamepad")
    parser.add_argument("--preview", default="on", choices=("on", "off"), help="show the preview window")
    parser.add_argument("--fullscreen", action="store_true")
    parser.add_argument("--headless", action="store_true", help="no window at all (for Steam shortcuts)")
    parser.add_argument("--dry-run", action="store_true", help="run the pipeline without USB")
    parser.add_argument("--status-file", default=None, help="write starting/running/failed/stopped here (for Vita Link)")
    parser.add_argument("--exit-on-unplug", action="store_true",
                        help="worker mode: stop when the Vita is gone or holds SELECT+START for 2 s")
    parser.add_argument("--duration", type=float, default=0, help="stop after this many seconds")
    args = parser.parse_args(argv)
    # Mirror captures the Deck's screen (gamescope / a Deck session). On any other
    # computer, say so and exit. --dry-run stays available so CI can exercise the pipeline.
    if not args.dry_run:
        import vitalink_platform
        if not vitalink_platform.deck_feature_allowed("mirror"):
            print(vitalink_platform.skip_line("mirror"), flush=True)
            return 0
    try:
        size = tuple(int(v) for v in args.size.lower().split("x"))
        assert len(size) == 2 and 64 <= size[0] <= 960 and 64 <= size[1] <= 544
    except Exception:
        parser.error("--size must look like 480x272 (64..960 x 64..544)")
    args.width, args.height = size
    args.preview = args.preview == "on"

    def on_signal(signum, frame):
        raise KeyboardInterrupt
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, on_signal)
    try:
        return run(args)
    except MirrorError as exc:
        print("mirror: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
