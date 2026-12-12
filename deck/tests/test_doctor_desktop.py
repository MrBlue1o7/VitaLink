#!/usr/bin/env python3
"""Desktop doctor wording: camera permission, SDL, and the Vita audio source.

From deck/:  python3 tests/test_doctor_desktop.py

No Vita, no PipeWire and no Mint machine are required. The sentences are what
a person reads; the hardware those sentences describe is unverified.
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DECK = os.path.dirname(HERE)
sys.path.insert(0, DECK)
sys.path.insert(0, os.path.join(DECK, "vendor"))

import vitalink_doctor as doc

ok = []


def check(name, cond, info=""):
    assert cond, "%s FAILED %s" % (name, info)
    ok.append(name)


# ---------------------------------------------------------------- 1. camera permission
denied = doc.video_permission_repair("/dev/video2", False)
check("not in the video group: names the group command", 'sudo usermod -aG video "$USER"' in denied, denied)
check("not in the video group: names the uaccess rule and says the app will not run it",
      "uaccess" in denied and "does not run" in denied and "INSTALL-LINUX.md" in denied)
check("not in the video group: says to log out, not only open a terminal",
      "log out" in denied and "not enough" in denied)
already = doc.video_permission_repair("/dev/video2", True)
check("already in the video group: says to log out and back in", "log out and back in" in already, already)
check("unknown group: still offers the udev rule",
      "no video group" in doc.video_permission_repair("/dev/video0", None) and "udevadm" in doc.video_permission_repair("/dev/video0", None))
check("the video probe uses that repair", "video_permission_repair" in open(os.path.join(DECK, "vitalink_doctor.py"), encoding="utf-8").read())

# user_in_group is safe when the group is missing
check("a group that does not exist is None, not a crash", doc.user_in_group("vitalink-no-such-group") is None)
check("an empty group list is not a member", doc.user_in_group("root", groups=[]) in (False, None))

# ---------------------------------------------------------------- 2. SDL
check("SDL repair names the bundled archive and the pip command",
      "vendor/" in doc.SDL_REPAIR and "PySDL2==0.9.17" in doc.SDL_REPAIR and "pysdl2-dll==2.32.10" in doc.SDL_REPAIR)
check("SDL repair does not tell the app to run sudo", "sudo" not in doc.SDL_REPAIR)

# ---------------------------------------------------------------- 3. audio source names (PipeWire and Pulse)
check("PipeWire is recognised inside PulseAudio's server name",
      doc.audio_server_kind("PulseAudio (on PipeWire 1.0.5)") == "PipeWire")
check("plain PulseAudio is recognised", doc.audio_server_kind("pulseaudio") == "PulseAudio")
check("an empty server name is unknown", doc.audio_server_kind("") == "" and doc.audio_server_name("nope") == "")
check("server name is the text after the colon",
      doc.audio_server_name("Server Name: PulseAudio (on PipeWire 1.0.5)\n") == "PulseAudio (on PipeWire 1.0.5)")

both = ("0\talsa_output.pci.monitor\n"
        "1\talsa_input.usb-Sony_PlayStation_Vita_vitastream-00.analog-stereo\n"
        "2\talsa_loopback_device.vitastream\n")
check("SteamOS loopback is preferred over the raw input, same as the audio router",
      doc.vita_source_name(both) == "alsa_loopback_device.vitastream")
check("a PC alsa_input source is used when it is the only Vita source",
      doc.vita_source_name("4\talsa_input.usb-PSVita_vitastream-00.analog-stereo\trunning\n")
      == "alsa_input.usb-PSVita_vitastream-00.analog-stereo")
check("a monitor of the Vita source is not the capture source",
      doc.vita_source_name("1\talsa_input.vitastream.monitor\n") is None)
check("no vita source is None", doc.vita_source_name("1\talsa_output.speakers.monitor\n") is None)


class _Result:
    def __init__(self, stdout, returncode=0):
        self.stdout, self.returncode = stdout, returncode


def _patch(which, run):
    old_which, old_run = doc.shutil.which, doc._run
    doc.shutil.which, doc._run = which, run
    return old_which, old_run


def _restore(saved):
    doc.shutil.which, doc._run = saved


saved = _patch(lambda name: None, lambda *a, **k: None)
try:
    missing = doc.probe_audio({})
finally:
    _restore(saved)
check("missing pactl is a warning with a package name",
      missing[0].status == doc.WARN and missing[0].key == "audio"
      and "pulseaudio-utils" in missing[0].repair and "PipeWire" in missing[0].repair
      and "Mint" in missing[0].repair, missing[0].repair)


def fake_run(cmd, timeout=3.0):
    if list(cmd)[:2] == ["pactl", "info"]:
        return _Result("Server Name: PulseAudio (on PipeWire 1.0.5)\nDefault Sink: alsa_output.pci.analog-stereo\n")
    if list(cmd)[:4] == ["pactl", "list", "short", "sources"]:
        return _Result("3\talsa_input.usb-Sony_PlayStation_Vita_vitastream-00.analog-stereo\trunning\n")
    return _Result("", 1)


saved = _patch(lambda name: "/usr/bin/pactl" if name == "pactl" else None, fake_run)
try:
    found = doc.probe_audio({"audio_enabled": True})
finally:
    _restore(saved)
by_key = {c.key: c for c in found}
check("a PipeWire source is ok and names PipeWire",
      by_key["audio-source"].status == doc.OK and "vitastream" in by_key["audio-source"].detail
      and "PipeWire" in by_key["audio-source"].detail, by_key["audio-source"].detail)
check("the output sink is still reported", by_key["audio"].status == doc.OK and "alsa_output" in by_key["audio"].detail)


def no_vita(cmd, timeout=3.0):
    if list(cmd)[:2] == ["pactl", "info"]:
        return _Result("Server Name: pulseaudio\nDefault Sink: alsa_output.speakers\n")
    return _Result("1\talsa_input.usb-webcam.analog-stereo\n")


saved = _patch(lambda name: "/usr/bin/pactl" if name == "pactl" else None, no_vita)
try:
    absent = doc.probe_audio({})
finally:
    _restore(saved)
src = [c for c in absent if c.key == "audio-source"][0]
check("no Vita source is a warning, not a crash", src.status == doc.WARN)
check("the warning tells you the two name shapes and that Mint is unverified",
      "vitastream" in src.repair and "alsa_loopback_device" in src.repair and "alsa_input" in src.repair
      and "pactl list short sources" in src.repair and "not been checked" in src.repair, src.repair)
check("PulseAudio is named when that is the server", "PulseAudio" in src.detail, src.detail)

print("desktop doctor: %d checks passed" % len(ok))
