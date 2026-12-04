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
print("v0.5.1 audio: %d checks passed" % len(ok))
