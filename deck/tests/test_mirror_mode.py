#!/usr/bin/env python3
"""v0.5.3: Mirror as a mode inside Vita Link (Game Mode worker), from deck/:
SDL_VIDEODRIVER=dummy python3 tests/test_mirror_mode.py"""
import argparse, os, signal, subprocess, sys, tempfile, time, types
sys.path.insert(0, os.getcwd()); sys.path.insert(0, os.path.join(os.getcwd(), "vendor"))
import warnings; warnings.filterwarnings("ignore")
import vitalink_mirror as vm
import vitalink_mirror_mode as mm
import vitalink_mapping as vmap

ok = []
def check(name, cond, info=""):
    if not cond:
        print("FAIL", name, info); sys.exit(1)
    ok.append(name)

# ---------------------------------------------------------------- 1. worker over systemd-run (faked)
calls = []
active = {"on": False}
def fake_run(args, **kw):
    calls.append(list(args))
    rc = 0
    if args[:3] == ["systemctl", "--user", "is-active"]: rc = 0 if active["on"] else 3
    if args[0] == "systemd-run": active["on"] = True
    if args[:3] == ["systemctl", "--user", "stop"]: active["on"] = False
    return types.SimpleNamespace(returncode=rc, stderr=b"")
tmp = tempfile.mkdtemp()
w = mm.MirrorWorker(tmp, python="/usr/bin/python3", run=fake_run, which=lambda n: "/usr/bin/" + n)
check("not running at first", not w.running())
check("start ok", w.start())
sr = [c for c in calls if c[0] == "systemd-run"]
check("one systemd-run", len(sr) == 1, sr)
c = sr[0]
check("fixed unit name (never two workers)", c[c.index("--unit") + 1] == mm.UNIT == "vitalink-mirror")
check("--user and --collect (nothing left behind)", "--user" in c and "--collect" in c)
check("clean stop signal is SIGTERM", "--property=KillSignal=SIGTERM" in c)
check("worker runs headless with exit-on-unplug", "--headless" in c and "--exit-on-unplug" in c)
check("Game Mode capture source by default", c[c.index("--source") + 1] == "pipewire")
check("worker script path", os.path.join(tmp, "vitalink_mirror.py") in c)
check("log goes to mirror-worker.log", any("mirror-worker.log" in x for x in c))
check("reset-failed before start", ["systemctl", "--user", "reset-failed", mm.UNIT] in calls)
check("running after start", w.running())
n = len(calls); check("second start does not spawn another", w.start() and not any(x[0] == "systemd-run" for x in calls[n:]))
check("stop", w.stop() and ["systemctl", "--user", "stop", mm.UNIT] in calls and not w.running())

def failing_run(args, **kw):
    if args[0] == "systemd-run": return types.SimpleNamespace(returncode=1, stderr=b"no user bus")
    return types.SimpleNamespace(returncode=3, stderr=b"")

# ---------------------------------------------------------------- 2. detached fallback, real process
tmp2 = tempfile.mkdtemp()
with open(os.path.join(tmp2, "vitalink_mirror.py"), "w") as f:
    f.write("import signal,sys,time,os\n"
            "d=os.path.dirname(os.path.abspath(__file__))\n"
            "def bye(*a):\n    open(os.path.join(d,'clean'),'w').write(' '.join(sys.argv[1:])); sys.exit(0)\n"
            "signal.signal(signal.SIGTERM,bye)\nopen(os.path.join(d,'started'),'w').close()\n"
            "while True: time.sleep(0.05)\n")
for label, kwargs in (("no systemd", dict(which=lambda n: None)),
                      ("systemd-run fails", dict(which=lambda n: "/usr/bin/" + n, run=failing_run))):
    for f in ("clean", "started"):
        try: os.unlink(os.path.join(tmp2, f))
        except OSError: pass
    w2 = mm.MirrorWorker(tmp2, **kwargs)
    check("%s: detached start" % label, w2.start())
    end = time.time() + 5
    while time.time() < end and not os.path.exists(os.path.join(tmp2, "started")): time.sleep(0.05)
    check("%s: worker process runs" % label, w2.running() and os.path.exists(w2.pid_path))
    check("%s: stop" % label, w2.stop())
    check("%s: stopped with SIGTERM (clean path)" % label, os.path.exists(os.path.join(tmp2, "clean")))
    check("%s: pid file removed, nothing running" % label, not os.path.exists(w2.pid_path) and not w2.running())

# ---------------------------------------------------------------- 3. capture source pieces
cmd = vm.pipewire_command("gst-launch-1.0", 480, 272, 30)
check("pipewire: gamescope node", "target-object=gamescope" in cmd)
check("pipewire: RGB16 at the frame size", "video/x-raw,format=RGB16,width=480,height=272,framerate=30/1" in cmd)
check("pipewire: frames to stdout", "fdsink" in cmd and "fd=1" in cmd)
os.environ["MIRROR_GST"] = "/nonexistent/gst-launch-1.0"
src, notes = vm.open_source("pipewire", 64, 64, 30)
check("pipewire missing -> test pattern with the reason", isinstance(src, vm.TestPattern) and any("pipewire" in n for n in notes), notes)
del os.environ["MIRROR_GST"]
t0 = time.monotonic()
try:
    vm.ProcessSource(["sleep", "30"], 64, 64, 30, "silent", first_frame_s=0.5); got = None
except vm.MirrorError as e:
    got = str(e)
check("a stream that never sends a frame fails fast", got and "no frame" in got and time.monotonic() - t0 < 3, got)
producer = [sys.executable, "-c", "import sys,time\nwhile True:\n sys.stdout.buffer.write(bytes([1,2])*64*64); sys.stdout.flush(); time.sleep(0.03)"]
ps = vm.ProcessSource(producer, 64, 64, 30, "fake", first_frame_s=3)
f1, f2 = ps.read(), ps.read(); ps.close()
check("process source: whole frames", len(f1) == len(f2) == 64 * 64 * 2 and f1[:2] == b"\x01\x02")
still = [sys.executable, "-c", "import sys,time\nsys.stdout.buffer.write(bytes([3,4])*64*64); sys.stdout.flush(); time.sleep(30)"]
ps = vm.ProcessSource(still, 64, 64, 20, "still", first_frame_s=3)
t0 = time.monotonic(); frames = [ps.read() for _ in range(10)]; dt = time.monotonic() - t0; ps.close()
check("still screen: the last frame is repeated at the frame rate (keeps the Vita's 500 ms watchdog fed)",
      all(f and f[:2] == b"\x03\x04" for f in frames) and 0.3 < dt < 1.5, dt)
short = [sys.executable, "-c", "import sys,time\nsys.stdout.buffer.write(bytes([5,6])*64*64*2); sys.stdout.flush(); time.sleep(0.5)"]
ps = vm.ProcessSource(short, 64, 64, 50, "short", first_frame_s=3)
try:
    for _ in range(20): ps.read()
    ended = False
except EOFError:
    ended = True
check("capture process ending -> EOFError (worker stops)", ended)

hold = {}
check("Vita stop: not pressed", not vm.vita_stop_held({"buttons": 0x1}, 0.0, hold))
check("Vita stop: SELECT+START not yet 2 s", not vm.vita_stop_held({"buttons": 0x9}, 1.0, hold) and not vm.vita_stop_held({"buttons": 0x9}, 2.5, hold))
check("Vita stop: held 2 s", vm.vita_stop_held({"buttons": 0x9}, 3.0, hold))
check("Vita stop: release resets", not vm.vita_stop_held(None, 3.1, hold) and "t" not in hold)

# ---------------------------------------------------------------- 4. worker run(): unplug, Vita stop, SIGTERM
def args_for(**kw):
    a = argparse.Namespace(source="test", width=64, height=64, fps=60, display=":0", no_pad=True, preview=False,
                           headless=True, fullscreen=False, dry_run=False, chunks=8, timeout_ms=50, input_ms=20,
                           duration=8, exit_on_unplug=True)
    a.__dict__.update(kw); return a

class GoneLink(vm.NullLink):
    def __init__(self, *a, **k): super().__init__(); GoneLink.closed = False
    def send_frame(self, frame, frame_id): raise vm.MirrorError("error", "USB error: No such device")
    def close(self): GoneLink.closed = True
real = vm.MirrorLink
vm.MirrorLink = GoneLink
t0 = time.monotonic(); code = vm.run(args_for())
check("unplugged Vita: worker stops with code 3", code == 3 and time.monotonic() - t0 < 6, code)
check("unplugged Vita: link closed", GoneLink.closed)

class StopLink:                       # not a NullLink: the run loop only polls input on a real link
    def __init__(self): self.inner = vm.NullLink(); self.sent_frames = 0
    def open(self): pass
    def send_frame(self, frame, frame_id): self.sent_frames += 1; return self.inner.send_frame(frame, frame_id)
    def __getattr__(self, k): return getattr(self.inner, k)
    def poll_input(self): return {"alive": True, "buttons": 0x9, "left": (128, 128), "right": (128, 128), "frame": 0}
    def close(self): StopLink.closed = True
vm.MirrorLink = lambda *a, **k: StopLink()
t0 = time.monotonic(); code = vm.run(args_for())
check("Vita SELECT+START 2 s: worker stops cleanly", code == 0 and 1.9 < time.monotonic() - t0 < 5 and StopLink.closed, code)
vm.MirrorLink = real

p = subprocess.Popen([sys.executable, "vitalink_mirror.py", "--dry-run", "--headless", "--source", "test", "--no-pad",
                      "--exit-on-unplug"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
time.sleep(1.5); p.send_signal(signal.SIGTERM)
try: out, _ = p.communicate(timeout=5)
except subprocess.TimeoutExpired: p.kill(); out = b"timeout"
check("SIGTERM (systemctl stop): exit 0, no traceback", p.returncode == 0 and b"Traceback" not in out, out[-300:])

# ---------------------------------------------------------------- 5. the app: switching order and states
# These checks are the Deck path. Point os-release at SteamOS so the v0.6 platform
# gate leaves Mirror enabled, the same as on a real Deck. The non-Deck skip is
# tests/test_platform.py. Assertions below are unchanged.
_steamos = tempfile.NamedTemporaryFile("w", delete=False, prefix="vitalink-os-")
_steamos.write("NAME=SteamOS\nID=steamos\n")
_steamos.close()
os.environ["VITALINK_OS_RELEASE"] = _steamos.name
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
import vitalink_app as app
order = []
class Rec:
    def __init__(self, name): self.name = name
    def __getattr__(self, attr):
        def f(*a, **k): order.append("%s.%s" % (self.name, attr)); return self
        return f
class FakeMirror:
    def __init__(self, ok=True): self.ok, self.on, self.last_error, self.source, self.st = ok, False, "boom", "pipewire", (None, "")
    def start(self): order.append("mirror.start"); self.on = self.ok; self.st = ("starting", "") if self.ok else (None, ""); return self.ok
    def stop(self): order.append("mirror.stop"); self.on = False; return True
    def running(self): return self.on
    def status(self): return self.st
def make_app(ok=True, bcd=0x0102):
    A = app.App.__new__(app.App)
    A.a = argparse.Namespace(audio=True, audio_latency=30, mirror_stay=False, experimental_mirror=True)
    A.audio, A.screen, A.controls, A.cap = Rec("audio"), Rec("screen"), Rec("controls"), Rec("cap")
    A.controls.next_try = 99.0
    A.mapper, A.doctor, A.logger, A.have_frame = None, None, None, True
    A.mirror, A.mirror_on, A.mirror_exit_at, A.mirror_next_check = FakeMirror(ok), False, None, 0.0
    A.mirror_wait_until = None
    A.next_cap_try, A.toast, A.toast_until, A.running = 5.0, "", 0.0, True
    A.make_audio = lambda: Rec("newaudio")
    vm.vita_bcd = lambda: bcd
    return A
A = make_app()
A.toggle_mirror(10.0)
check("Mirror on: release order audio, screen, controls (NEUTRAL), capture, then worker",
      order == ["audio.stop", "screen.close", "controls.stop", "cap.close", "mirror.start"], order)
check("Mirror on: state", A.mirror_on and A.cap is None and not A.have_frame)
check("Mirror starting: the window stays until the worker says running", A.mirror_exit_at is None and "STARTING" in A.toast)
A.mirror_tick(11.5)
check("still starting: window stays", A.running and A.mirror_exit_at is None)
A.mirror.st = ("running", "pipewire")
A.mirror_tick(12.0)
check("worker running: window closes back to Steam soon", A.mirror_exit_at is not None and "MIRROR ON" in A.toast)
A.mirror_tick(A.mirror_exit_at + 0.01)
check("window closes at the set time", not A.running)
A.running = True; del order[:]
A.toggle_mirror(20.0)
check("Mirror off: worker stopped before anything is reclaimed",
      order[0] == "mirror.stop" and "newaudio.start" in order, order)
check("Mirror off: controls retry now, capture retries now", A.controls.next_try == 0.0 and A.next_cap_try == 0.0)
check("Mirror off: state", not A.mirror_on and A.mirror_exit_at is None)
A = make_app(ok=False); del order[:]
A.toggle_mirror(1.0)
check("worker failed to start: back to normal with a message",
      not A.mirror_on and "MIRROR FAILED" in A.toast and "newaudio.start" in order and A.mirror_exit_at is None)
# the 11:17 PM case: the worker started, found the old plugin and exited
A = make_app(bcd=None); A.toggle_mirror(1.0); del order[:]
A.mirror.st = ("failed", "plugin advertises 0x0101: it cannot receive frames"); A.mirror.on = False
A.mirror_tick(2.0)
check("worker failed: Vita Link stays open with the reason, normal mode resumes",
      A.running and not A.mirror_on and A.mirror_exit_at is None and "0X0101" in A.toast and "newaudio.start" in order, A.toast)
A = make_app(bcd=None); A.toggle_mirror(1.0); A.mirror.on = False; del order[:]
A.mirror_tick(2.0)
check("worker died without a status: stays open, says so", A.running and not A.mirror_on and "WORKER EXITED" in A.toast)
A = make_app(bcd=None); A.toggle_mirror(1.0)
A.mirror_tick(1.0 + A.MIRROR_WAIT_S + 0.1)
check("worker never answers: stopped, back to normal", not A.mirror_on and "NO ANSWER" in A.toast and A.running)
A = make_app(bcd=0x0101); del order[:]
A.toggle_mirror(1.0)
check("old plugin (0x0101) on the Vita: Mirror not started, nothing released, clear message",
      not A.mirror_on and order == [] and "HAS NO MIRROR MODE" in A.toast and "EXPERIMENTAL PLUGIN BUILD" in A.toast
      and "RESTART" not in A.toast, A.toast)
A = make_app(); A.toggle_mirror(1.0); A.mirror.st = ("running", ""); A.mirror_tick(2.1)
A.mirror_exit_at = None; A.mirror.on = False; A.mirror.st = ("stopped", "(code 3)"); del order[:]
A.mirror_tick(100.0)
check("worker ended by itself (unplug / Vita stop): app resumes", not A.mirror_on and "MIRROR ENDED" in A.toast and "newaudio.start" in order)
A = make_app(); A.mapper = object(); del order[:]
A.toggle_mirror(1.0)
check("no Mirror while the mapper is open", not A.mirror_on and order == [])

# ---------------------------------------------------------------- 5b. v0.5.0: Mirror is hidden unless EXPERIMENTAL_MIRROR=1
A = make_app(); A.a.experimental_mirror = False; del order[:]
A.toggle_mirror(1.0)
check("flag off: Select+R1 / F9 starts nothing and releases nothing", not A.mirror_on and order == [] and A.mirror_wait_until is None, order)
check("flag off: short 'not in this release' toast, no 'restart the Vita' message",
      "ISN'T IN THIS RELEASE" in A.toast and "RESTART" not in A.toast and A.toast_until == 4.0, A.toast)
check("flag off: the window and the Vita's controls/audio/video stay as they were", A.running and A.have_frame and A.cap is not None)
A = make_app(); A.a.experimental_mirror = False; A.mirror_on = True; A.mirror.on = True; del order[:]
A.toggle_mirror(1.0)
check("flag off but a worker is left running: it can still be stopped", order[0] == "mirror.stop" and not A.mirror_on, order)
src = open("vitalink_app.py").read()
check("flag defaults to off (conf EXPERIMENTAL_MIRROR or env VITALINK_EXPERIMENTAL_MIRROR)",
      'yes("EXPERIMENTAL_MIRROR")' in src and "VITALINK_EXPERIMENTAL_MIRROR" in src)
check("START_MODE=mirror only starts Mirror with the flag on", 'getattr(self.a, "experimental_mirror", False)\n                    and getattr(self.a, "start_mode"' in src)
check("overlay hint is added only with the flag on", 'if getattr(self.a, "experimental_mirror", False):\n            lines.insert' in src
      and '"MODE VITA -> DECK   SELECT+R1 = MIRROR (DECK -> VITA)",\n                 self.screen.hud()' not in src)
conf = open("vitalink.conf.example").read()
check("example conf documents the flag, commented out (off)", "#EXPERIMENTAL_MIRROR=0" in conf and "\nEXPERIMENTAL_MIRROR=" not in conf)
check("shipped vitalink.conf does not enable it", "EXPERIMENTAL_MIRROR=1" not in open("vitalink.conf").read())
check("main() reads the flag into a.experimental_mirror", "a.experimental_mirror =" in src)

# ---------------------------------------------------------------- 6. uinput ioctl arguments (EINVAL on the Deck)
import fcntl as _fcntl
seen = []
real_ioctl = _fcntl.ioctl
_fcntl.ioctl = lambda fd, req, arg=0, *r: seen.append((req, arg))
pad = vm.VirtualPad.__new__(vm.VirtualPad); pad.fd = 99; pad.previous = {}
pad._configure(b"Vita Link Mirror")
_fcntl.ioctl = real_ioctl
bits = [a for r, a in seen if r in (vm.VirtualPad.UI_SET_EVBIT, vm.VirtualPad.UI_SET_KEYBIT, vm.VirtualPad.UI_SET_ABSBIT)]
check("uinput: UI_SET_*BIT get the number itself, not a buffer (pointer -> EINVAL)", bits and all(isinstance(a, int) for a in bits), bits[:3])
check("uinput: EV_KEY and EV_ABS enabled", (vm.VirtualPad.UI_SET_EVBIT, vm.EV_KEY) in seen and (vm.VirtualPad.UI_SET_EVBIT, vm.EV_ABS) in seen)
check("uinput: device created last", seen[-1][0] == vm.VirtualPad.UI_DEV_CREATE)

# ---------------------------------------------------------------- 7. worker status file
st = os.path.join(tempfile.mkdtemp(), "status")
class NoVita(vm.NullLink):
    def open(self): raise vm.MirrorError("no-mirror", "plugin advertises 0x0101: it cannot receive frames")
vm.MirrorLink = lambda *a, **k: NoVita()
code = vm.run(args_for(status_file=st, duration=1))
check("worker: old plugin -> status 'failed <reason>'", code == 2 and open(st).read().startswith("failed plugin advertises 0x0101"), open(st).read())
code = vm.run(args_for(status_file=st, duration=1, dry_run=True))
check("worker: dry run reached running then stopped", code == 0 and open(st).read().startswith("stopped"), open(st).read())
vm.MirrorLink = real
w3 = mm.MirrorWorker(tempfile.mkdtemp(), run=fake_run, which=lambda n: "/usr/bin/" + n)
check("worker command passes the status file", "--status-file" in w3.command() and w3.status_path in w3.command())
open(w3.status_path, "w").write("running pipewire\n")
check("status() parses", w3.status() == ("running", "pipewire"))

check("View+R1 is a hotkey the mapper warns about", "RB" in vmap.SELECT_COMBO_SHADOWED)
src = open("vitalink_app.py").read()
check("Select+R1 toggles Mirror", "edge(sdl2.SDL_CONTROLLER_BUTTON_RIGHTSHOULDER): self.toggle_mirror(now)" in src)
check("R1 is not sent to the Vita while Select is held", '"DPAD_RIGHT", "RB")' in src)
check("no separate Mirror menu entry", not os.path.exists("vitalink-mirror.desktop.in")
      and "vitalink-mirror.desktop.in\" >" not in open("install-deck.sh").read())

print("v0.5.3 mirror mode: %d checks passed" % len(ok))
