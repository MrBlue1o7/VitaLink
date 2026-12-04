#!/usr/bin/env python3
"""v0.5.1 audio: a Deck with no real output (default sink auto_null) is reported, not silently 'AUDIO ON',
and the Vita loopback is reloaded onto the real output when it comes back. Fake pactl, no sound server.
Run from deck/: python3 tests/test_audio_v051.py"""
import os, sys, tempfile
sys.path.insert(0, os.getcwd())
import vitalink_audio as va
import vitalink_doctor as vd

ok = []
def check(name, cond, info=""):
    if not cond:
        print("FAIL", name, info); sys.exit(1)
    ok.append(name)

class FakePulse:
    def __init__(self):
        self.sink = "auto_null"; self.sources = ["alsa_loopback_device.alsa_input.usb-SONY_vitastream_vitastream-02.analog-stereo"]
        self.modules = {}; self.next = 536870916; self.loads = []
    def __call__(self, *args, timeout=3.0):
        if args == ("info",):
            return "Server Name: PulseAudio (on PipeWire 1.6.8)\nDefault Sink: %s\nDefault Source: x\n" % self.sink
        if args[:3] == ("list", "short", "sources"):
            return "".join("%d\t%s\tPipeWire\ts16le 2ch 48000Hz\tRUNNING\n" % (i, n) for i, n in enumerate(self.sources))
        if args[:3] == ("list", "short", "modules"):
            return "".join("%s\tmodule-loopback\t%s\n" % (m, a) for m, a in self.modules.items())
        if args[0] == "load-module":
            mid = str(self.next); self.next += 1; self.modules[mid] = " ".join(args[2:]); self.loads.append(self.sink); return mid + "\n"
        if args[0] == "unload-module":
            self.modules.pop(args[1], None); return ""
        raise AssertionError(args)

fp = FakePulse(); va._pactl = fp
logs = []
state = os.path.join(tempfile.mkdtemp(), "state")
r = va.AudioRoute(state, 30, log=logs.append, poll_s=99)
r._spawn_watcher = lambda mid: None
r.tick()
check("no real output -> status no-output (not 'on')", r.status == "no-output", r.status)
check("the reason is logged once, in plain words", sum("no real output device" in l for l in logs) == 1, logs)
r.tick()
check("not logged again every poll", sum("no real output device" in l for l in logs) == 1)
check("loopback still loaded (ready for when output returns)", len(fp.modules) == 1)
first = next(iter(fp.modules))
fp.sink = "alsa_output.pci-0000_04_00.5-platform-acp5x_mach.0.HiFi__Speaker__sink"
r.tick()
check("speakers back -> status on", r.status == "on", r.status)
check("loopback reloaded onto the real output", first not in fp.modules and len(fp.modules) == 1 and fp.loads[-1] == fp.sink, (fp.modules, fp.loads))
before = dict(fp.modules); r.tick()
check("no reload churn once playing", fp.modules == before)
fp.sink = "alsa_output.pci-0000_04_00.5-platform-acp5x_mach.0.HiFi__Headphones__sink"; r.tick()
check("switching between real outputs does not reload (PipeWire moves the stream)", fp.modules == before and r.status == "on")
r.stop()
check("stop unloads", not fp.modules and r.status == "off")
check("no-output helper", va.no_output("auto_null") and va.no_output("") and not va.no_output("alsa_output.x"))

# doctor
class R:  # subprocess.CompletedProcess stand-in
    def __init__(self, out): self.returncode, self.stdout = 0, out
vd.shutil.which = lambda n: "/usr/bin/pactl"
vd._run = lambda cmd: R("Default Sink: auto_null\n") if cmd[1] == "info" else R("1\talsa_input.usb-SONY_vitastream\tx\n")
c = vd.probe_audio({"audio_enabled": True})
check("doctor: auto_null is a FAIL with a real fix", c[0].status == vd.FAIL and "reboot" in c[0].repair.lower(), c[0])
vd._run = lambda cmd: R("Default Sink: alsa_output.speaker\n") if cmd[1] == "info" else R("")
check("doctor: real sink is OK", vd.probe_audio({"audio_enabled": True})[0].status == vd.OK)
# v0.5.2: Deck listening (ALSA capture RUNNING) but the Vita sends no packets -> "no-data", logged once
root = tempfile.mkdtemp(); os.makedirs(os.path.join(root, "card2", "pcm0c", "sub0"))
open(os.path.join(root, "cards"), "w").write(" 1 [acp5x          ]: acp5x - acp5x\n 2 [vitastream     ]: USB-Audio - vitastream\n")
def set_ptr(state, ptr):
    open(os.path.join(root, "card2", "pcm0c", "sub0", "status"), "w").write("state: %s\nowner_pid   : 1468\nhw_ptr      : %d\nappl_ptr    : 0\n" % (state, ptr))
set_ptr("RUNNING", 0)
check("capture status is read", va.vita_capture_ptr(root=root) == ("RUNNING", 0))
fp.sink = "alsa_output.speaker"
s4 = va.AudioRoute(state, 30, log=logs.append, poll_s=99); s4._spawn_watcher = lambda mid: None; s4.proc_root = root
logs.clear(); s4.tick()
check("first look: not yet silent", s4.status == "on", s4.status)
check("frozen hw_ptr past the limit -> silent", s4.vita_silent(now=s4._ptr_t + va.SILENT_AFTER_S + 1))
check("silent Vita is logged once, pointing at the Vita side", sum("sends NO audio" in l for l in logs) == 1, logs)
s4._ptr_t -= 100; s4.tick(); s4.tick()
check("status no-data, logged still once", s4.status == "no-data" and sum("sends NO audio" in l for l in logs) == 1, (s4.status, logs))
set_ptr("RUNNING", 4800); s4.tick()
check("packets flowing again -> on, and said so", s4.status == "on" and any("sending sound again" in l for l in logs), (s4.status, logs))
set_ptr("closed", 0); s4._ptr_t = -1000; s4.tick()
check("capture not running -> no silent alarm", s4.status == "on")
check("no vitastream card -> None", va.vita_capture_ptr(root=tempfile.mkdtemp()) is None)
# v0.5.2: the exit watcher (heartbeat on the state file; survives Steam killing the game's process tree)
import subprocess, time as _t, json as _json
wd = tempfile.mkdtemp(); calls = os.path.join(wd, "calls")
open(os.path.join(wd, "pactl"), "w").write('#!/bin/sh\necho "$@" >> %s\n'
    'if [ "$1" = list ]; then printf "77\\tmodule-loopback\\tsource=x sink_input_properties=media.name=VitaLinkAudio\\n"; fi\n' % calls)
os.chmod(os.path.join(wd, "pactl"), 0o755)
env = dict(os.environ, PATH=wd + ":" + os.environ["PATH"])
def run_watch(state_obj, age_s, remove_after=None, stale=3):
    st = os.path.join(wd, "state")
    if os.path.exists(calls): os.remove(calls)
    if state_obj is not None:
        open(st, "w").write(_json.dumps(state_obj))
        os.utime(st, (_t.time() - age_s, _t.time() - age_s))
    elif os.path.exists(st): os.remove(st)
    p = subprocess.Popen(["sh", "-c", va.watcher_script("77", st, stale_s=stale, interval_s=0.2)], env=env)
    if remove_after is not None:
        _t.sleep(remove_after); os.remove(st)
    p.wait(timeout=15)
    return open(calls).read() if os.path.exists(calls) else "", os.path.exists(st)
out, left = run_watch({"module": "77", "pid": 1}, age_s=60)
check("app gone (stale heartbeat) -> watcher unloads our loopback and clears state", "unload-module 77" in out and not left, out)
out, left = run_watch({"module": "77", "pid": 1}, age_s=0, remove_after=0.5)
check("clean exit (state removed) -> watcher leaves, unloads nothing", "unload-module" not in out, out)
out, left = run_watch({"module": "99", "pid": 1}, age_s=60)
check("newer Vita Link owns the state (other module) -> watcher leaves it alone", "unload-module" not in out and left, out)
check("watcher does not use a pid (works across Steam's process tree)", "kill -0" not in va.watcher_script("77", "/tmp/x"))
# heartbeat keeps the state fresh while loaded
hb = va.AudioRoute(os.path.join(wd, "hb.state"), 30, log=logs.append, poll_s=99); hb._spawn_watcher = lambda mid: None
fp.sink = "alsa_output.speaker"; hb.tick()
os.utime(hb.state_path, (1, 1)); hb.tick()
check("tick refreshes the heartbeat", os.path.getmtime(hb.state_path) > _t.time() - 5)
hb.stop(); check("stop removes the state file (tells the watcher: clean exit)", not os.path.exists(hb.state_path))
# a signal arriving while stop() already holds the lock must not deadlock
r9 = va.AudioRoute(os.path.join(wd, "r9.state"), 30, log=logs.append, poll_s=99); r9._spawn_watcher = lambda mid: None
r9.tick()
with r9.lock: r9.stop()
check("stop is re-entrant (signal during stop)", r9.status == "off")
# v0.5.3: crunchy audio after plug-in -> one settle reload once the Vita's packets flow steadily
fp.modules.clear(); logs.clear()
st5 = va.AudioRoute(os.path.join(tempfile.mkdtemp(), "s5"), 30, log=logs.append, poll_s=99, settle_s=3)
st5._spawn_watcher = lambda mid: None; st5.proc_root = root
set_ptr("RUNNING", 100); st5.tick()
first = st5.module
check("settle: loopback loaded at once (sound starts right away)", first is not None)
check("settle: first sample only", not st5.settle_tick(now=100.0) and st5.flowing_since is None)
set_ptr("RUNNING", 100)
check("settle: no packets moving -> no reload", not st5.settle_tick(now=101.0))
set_ptr("RUNNING", 5000); check("settle: packets start", not st5.settle_tick(now=102.0) and st5.flowing_since == 102.0)
set_ptr("RUNNING", 9000); check("settle: not steady long enough", not st5.settle_tick(now=104.0))
set_ptr("RUNNING", 20000)
check("settle: steady 3 s -> reload once", st5.settle_tick(now=105.5) and st5.module and st5.module != first
      and first not in fp.modules and len(fp.modules) == 1, (first, st5.module, fp.modules))
check("settle: logged", any("reloading the loopback once" in l for l in logs), logs)
set_ptr("RUNNING", 40000)
check("settle: only once per plug-in", not st5.settle_tick(now=200.0))
fp.sources_saved = fp.sources; fp.sources = []; st5.tick()
check("settle: unplug resets it", not st5.settled and st5.module is None)
fp.sources = fp.sources_saved; st5.tick()
check("settle: next plug-in settles again", st5.module is not None and not st5.settled)
off = va.AudioRoute(os.path.join(tempfile.mkdtemp(), "s6"), 30, log=logs.append, poll_s=99, settle_s=0)
off._spawn_watcher = lambda mid: None; off.proc_root = root; off.tick()
check("settle: AUDIO_SETTLE_S=0 turns it off", not off.settle_tick(now=1e6))
print("v0.5.1 audio: %d checks passed" % len(ok))
