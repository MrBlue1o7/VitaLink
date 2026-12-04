#!/usr/bin/env python3
"""Frame-generation pacing (v0.5.3): PresentPacer decisions, VITALINK_PACED from the environment, and a headless run of
the real app loop with a fake 30 fps video source: presents follow new frames and screen changes (not the 250 Hz control
tick), the control tick keeps running, and toggling the overlay never creates a texture or renderer again.
Run from deck/: SDL_VIDEODRIVER=dummy python3 tests/test_lsfg_pacing.py"""
import os, re, subprocess, sys, textwrap
os.environ.setdefault("SDL_VIDEODRIVER", "dummy"); os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
sys.path.insert(0, os.getcwd())
import vitalink_app as app

ok = []
def check(name, cond, info=""):
    if not cond:
        print("FAIL", name, info); sys.exit(1)
    ok.append(name)

# ---- environment switch: only run-lsfg.sh (VITALINK_LSFG) can turn pacing on
check("plain start: pacing off", app.lsfg_paced_from_env({}) is False)
check("plain start with VITALINK_PACED set: still off", app.lsfg_paced_from_env({"VITALINK_PACED": "1"}) is False)
check("run-lsfg.sh start: pacing on", app.lsfg_paced_from_env({"VITALINK_LSFG": "1"}) is True)
check("run-lsfg.sh start, PACED=1: on", app.lsfg_paced_from_env({"VITALINK_LSFG": "1", "VITALINK_PACED": "1"}) is True)
for off in ("0", "off", "No", "false"):
    check("PACED=%s: off" % off, app.lsfg_paced_from_env({"VITALINK_LSFG": "1", "VITALINK_PACED": off}) is False)

# ---- PresentPacer: decisions
P = app.PresentPacer()
sig = ("a",)
check("first tick presents", P.due(0.0, False, sig) == "first")
P.done(0.0, "first", sig)
check("idle tick: nothing to present", P.due(0.004, False, sig) is None)
check("a new video frame presents", P.due(0.010, True, sig) == "frame")
P.done(0.010, "frame", sig)
check("screen change (overlay) presents without a frame", P.due(0.014, False, ("b",)) == "ui")
P.done(0.014, "ui", ("b",))
check("same screen again: nothing", P.due(0.018, False, ("b",)) is None)
check("heartbeat after HEARTBEAT_S", P.due(0.014 + P.HEARTBEAT_S + 0.001, False, ("b",)) == "heartbeat")
check("always (mapper/doctor/mirror) presents every pass", P.due(0.02, False, ("b",), always=True) == "always")

# simulate 4 s of 250 Hz ticks with 30 fps video and an overlay toggle every second
P = app.PresentPacer(); t = 0.0; frame_t = 0.0; frames = ticks = 0; ov = False
while t < 4.0:
    nf = False
    if t >= frame_t: nf = True; frames += 1; frame_t += 1 / 30
    if int(t) != int(t - 0.004) and t >= 1: ov = not ov
    s = (ov,)
    why = P.due(t, nf, s)
    if why: P.done(t, why, s)
    ticks += 1; t += 0.004
check("simulated: 250 control ticks a second", 245 <= ticks / 4 <= 255, ticks)
check("simulated: presents = video frames + a few UI changes, nowhere near the tick rate",
      frames <= P.presents <= frames + 6 and P.presents / 4 < 40, (frames, P.presents))
check("simulated: every present has a cause", P.presents == P.new_frame_presents + P.ui_presents + P.heartbeat_presents + 1)

# ---- the real loop, headless, fake 30 fps video
DRIVER = textwrap.dedent('''
    import sys, time
    sys.path.insert(0, %r)
    import vitalink_app as app
    state = {"next": None}
    def fake_try_open(self): pass
    def fake_pump(self):
        now = time.monotonic()
        if state["next"] is None: state["next"] = now
        if now >= state["next"]:
            state["next"] += 1 / 30.0
            if state["next"] < now: state["next"] = now + 1 / 30.0
            self.have_frame = True; self.frames += 1
            return True
        return False
    app.App.try_open_capture = fake_try_open
    app.App.pump_video = fake_pump
    sys.argv = ["vitalink_app.py", "--dry-run", "--no-audio", "--controls", "wifi", "--quit-after", "5",
                "--test-keys", "1.5:down:F1,1.6:up:F1,2.5:down:F1,2.6:up:F1,3.5:down:F1,3.6:up:F1"]
    sys.exit(app.main())
''' % os.getcwd())
env = dict(os.environ, VITALINK_LSFG="1", VITALINK_PACED="1", VITALINK_LSFG_DEBUG="1", VITALINK_LSFG_INFO="lsfg config: test")
r = subprocess.run([sys.executable, "-c", DRIVER], env=env, capture_output=True, text=True, timeout=60)
out = r.stdout + r.stderr
check("paced run exits cleanly", r.returncode == 0, out[-600:])
check("startup says pacing is on", "frame generation pacing: present on new video / UI change only, control tick 250 Hz" in out, out[:800])
check("startup repeats the lsfg config line", "frame generation lsfg config: test" in out)
lines = [l for l in out.splitlines() if l.startswith("lsfg: ")]
check("one lsfg: line a second with LSFG_DEBUG", len(lines) >= 3, out[-800:])
def f(l, key): return float(re.search(key + r"=(\d+)", l).group(1))
steady = lines[1:4] if len(lines) >= 4 else lines[1:]
for l in steady:
    check("passes (control ticks) stay high: %s" % l[:60], f(l, "passes") >= 120, l)
    check("presents follow the video, not the ticks: %s" % l[:70], 15 <= f(l, "presents") <= 45, l)
last = lines[-1]
check("textures created: exactly 1 even after overlay toggles", f(last, "textures") == 1, last)
check("renderers created: exactly 1 even after overlay toggles", f(last, "renderers") == 1, last)
check("overlay toggles were really made", f(last, "overlay-toggles") >= 3, last)
check("video frames are the main cause of presents", sum(f(l, "frame") for l in steady) >= 0.6 * sum(f(l, "presents") for l in steady), steady)

# ---- legacy path unchanged: no VITALINK_LSFG -> no pacing line, no lsfg: lines
env2 = {k: v for k, v in os.environ.items() if not k.startswith("VITALINK_")}
r = subprocess.run([sys.executable, "-c", DRIVER.replace('"5",', '"2",')], env=env2, capture_output=True, text=True, timeout=60)
out2 = r.stdout + r.stderr
check("legacy run exits cleanly", r.returncode == 0, out2[-400:])
check("legacy run: no pacing/debug output", "frame generation" not in out2 and not [l for l in out2.splitlines() if l.startswith("lsfg: ")])

# ---- the overlay toggle is a flag, nothing else (static guard: no window/renderer/texture call in toggle_overlay)
import inspect
src = inspect.getsource(app.App.toggle_overlay)
check("toggle_overlay touches no renderer, texture or window", not re.search(r"sdl2\.|ensure_texture|CreateRenderer|CreateTexture", src), src)

print("OK: %d checks" % len(ok))
