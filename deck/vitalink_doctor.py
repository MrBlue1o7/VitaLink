#!/usr/bin/env python3
# Vita Link doctor ("why isn't it working?"): checks the pieces that make a setup fail and says what
# to do about each one. Read-only by design: it claims no USB interface, changes no setting, and only
# opens the camera node when nothing is streaming. MIT License, see LICENSE.
#
# Two ways in: `vitalink_app.py --doctor` prints a report to copy into a bug report, and Select + D-pad
# Right (F7) shows the short version in the app. Every probe is isolated: a probe that raises becomes
# a failed check, never a crashed app.
import errno, glob, os, platform, re, shutil, subprocess, sys

OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"
SEVERITY = {OK: 1, WARN: 2, FAIL: 3, SKIP: 0}
VITA_VID, VITA_PID = 0x054C, 0x1337
DISPLAY_MIN_BCD = 0x0101
PROBE_ORDER = ("python", "platform", "sdl", "usb", "video", "audio", "controls", "config")


class Check:
    """One result: what was checked, what was seen, and what to do about it."""

    __slots__ = ("key", "label", "status", "detail", "repair")

    def __init__(self, key, label, status, detail, repair=""):
        self.key, self.label, self.status = key, label, status
        self.detail, self.repair = detail, repair

    def text(self):
        return "%s %s: %s" % (self.status.upper(), self.label, self.detail)

    def __repr__(self):
        return "Check(%r, %r, %r)" % (self.key, self.status, self.detail)


# --------------------------------------------------------------------------- privacy
_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
_HOME = re.compile(r"/(?:home|Users)/[^/\s]+")
_USERNAME = re.compile(r"\buser(?:name)?[=:]\s*\S+", re.IGNORECASE)


def redact(text, paths=()):
    """Removes what must not end up in a public issue: IPv4 addresses and home folders."""
    out = _IPV4.sub("x.x.x.x", text)
    out = _HOME.sub("~", out)
    out = _USERNAME.sub(lambda m: m.group(0).split("=")[0].split(":")[0] + "=<hidden>", out)
    for path in paths:
        if path and len(path) > 1:
            out = out.replace(path, "~")
    return out


# --------------------------------------------------------------------------- probes
def _run(cmd, timeout=3.0):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None


def _num(value, fmt="%.0f"):
    try:
        return fmt % float(value)
    except (TypeError, ValueError):
        return "--"


def probe_platform(context=None):
    """Steam Deck features (Mirror, frame generation) and whether this computer is one."""
    import vitalink_platform as plat
    names = ", ".join(plat.feature_blurb(name) for name in plat.deck_only_features())
    if plat.is_steamos():
        return [Check("platform", "platform", OK,
                      "SteamOS. Deck-only features stay available: %s" % names)]
    return [Check("platform", "platform", SKIP,
                  "not SteamOS, so Deck-only features are skipped: %s" % names,
                  "This is normal on a Linux PC. Video, audio and controls are unchanged. "
                  "Mirror and frame generation stay on the Steam Deck.")]


def probe_python(context=None):
    v = sys.version_info
    status = OK if v >= (3, 8) else FAIL
    return [Check("python", "python", status, "%d.%d.%d" % (v[0], v[1], v[2]),
                  "" if status == OK else "install Python 3.8 or newer")]


SDL_REPAIR = (
    "The window needs PySDL2 and SDL2. A release archive already bundles them in vendor/. "
    "If you are running from a git checkout, install the same versions: "
    "python3 -m pip install --user PySDL2==0.9.17 pysdl2-dll==2.32.10 "
    "On SteamOS, run install-deck.sh again from a release archive."
)


def probe_sdl(context=None):
    try:
        import warnings
        warnings.filterwarnings("ignore")
        import sdl2
        version = sdl2.SDL_version()
        sdl2.SDL_GetVersion(version)
        return [Check("sdl", "sdl", OK, "PySDL2 with SDL %d.%d.%d" % (version.major, version.minor, version.patch))]
    except Exception as exc:
        return [Check("sdl", "sdl", FAIL, "%s: %s" % (type(exc).__name__, exc), SDL_REPAIR)]


def _find_vita_device(usbin):
    import usb.core
    lock = getattr(usbin, "USB_LOCK", None)
    if lock is None:
        return usb.core.find(idVendor=VITA_VID, idProduct=VITA_PID, backend=usbin.get_backend())
    with lock:   # never touch libusb while the input sender is inside it
        return usb.core.find(idVendor=VITA_VID, idProduct=VITA_PID, backend=usbin.get_backend())


def probe_usb(context=None):
    checks = []
    try:
        import vitalink_usbinput as usbin
    except Exception as exc:
        return [Check("usb", "usb", FAIL, "vitalink_usbinput does not import: %s" % exc,
                      "run from the extracted Vita Link folder, or reinstall with install-deck.sh")]
    try:
        import usb
        import usb.core
        import usb.util
    except Exception as exc:
        return [Check("usb", "pyusb", FAIL, "cannot import pyusb: %s" % exc,
                      "the release archive has pyusb in vendor/; use install-deck.sh")]

    path = usbin.find_libusb()
    checks.append(Check("libusb", "libusb", OK, path) if path else
                  Check("libusb", "libusb", FAIL, "libusb-1.0 not found",
                        "install libusb (SteamOS has it; elsewhere: libusb-1.0-0) or set VITALINK_LIBUSB"))
    checks.append(Check("pyusb", "pyusb", OK, "pyusb %s" % getattr(usb, "__version__", "?")))
    if not path:
        return checks

    try:
        dev = _find_vita_device(usbin)
    except Exception as exc:
        checks.append(Check("device", "usb device", FAIL, "USB enumeration failed: %s" % exc,
                            "replug the Vita; if this repeats, send this report"))
        return checks
    if dev is None:
        checks.append(Check("device", "usb device", FAIL, "no 054c:1337 device on USB",
                            "is the Vita on with the plugin loaded, and the cable a data cable? "
                            "try another port, or a powered hub"))
        return checks
    checks.append(Check("device", "usb device", OK,
                        "054c:1337 at bus %s address %s" % (getattr(dev, "bus", "?"), getattr(dev, "address", "?"))))

    try:
        lock = getattr(usbin, "USB_LOCK", None)
        if lock is None:
            cfg = dev.get_active_configuration()
        else:
            with lock:
                cfg = dev.get_active_configuration()
    except Exception as exc:
        code = getattr(exc, "errno", None)
        if code in (errno.EACCES, errno.EPERM):
            checks.append(Check("permission", "usb permission", FAIL,
                                "no permission for the Vita's USB device",
                                "install the uaccess rule in deck/70-vitalink-vitastream.rules "
                                "(see deck/INSTALL-DECK.md), then replug"))
        elif code == errno.EBUSY:
            checks.append(Check("permission", "usb permission", WARN,
                                "the Vita's USB device is busy (%s)" % exc,
                                "quit other Vita Link instances or programs using the Vita"))
        else:
            checks.append(Check("permission", "usb permission", FAIL, "USB read failed: %s" % exc,
                                "replug the Vita"))
        return checks
    checks.append(Check("permission", "usb permission", OK, "configuration descriptors readable"))

    try:
        intf = usb.util.find_descriptor(cfg, bInterfaceClass=0xFF, bInterfaceSubClass=ord("V"),
                                        bInterfaceProtocol=ord("L"))
    except Exception:
        intf = None
    if intf is None:
        checks.append(Check("interface", "input interface", FAIL,
                            "the Vita is streaming, but has no Vita Link input interface (stock vitastream plugin)",
                            "install the vitastream-vitalink plugin, then reboot the Vita"))
    else:
        checks.append(Check("interface", "input interface", OK, "interface %d present" % intf.bInterfaceNumber))

    bcd = int(getattr(dev, "bcdDevice", 0) or 0)
    if bcd >= DISPLAY_MIN_BCD:
        checks.append(Check("plugin", "plugin version", OK, "bcdDevice 0x%04x" % bcd))
    elif bcd == 0x0100:
        checks.append(Check("plugin", "plugin version", WARN, "bcdDevice 0x0100 (first fork release)",
                            "update the plugin to v2.3-vl2 or newer: 0x0100 cannot switch the Vita panel backlight"))
    else:
        checks.append(Check("plugin", "plugin version", WARN, "bcdDevice 0x%04x (unexpected)" % bcd,
                            "reinstall the plugin from its release page"))
    return checks


def user_in_group(name, groups=None):
    """True or False when the group exists, None when it does not or cannot be read."""
    import grp
    try:
        gid = grp.getgrnam(name).gr_gid
    except (KeyError, OSError):
        return None
    if groups is None:
        try:
            groups = os.getgroups()
        except OSError:
            return None
    return gid in groups


def video_permission_repair(dev, in_video_group):
    """Plain-English fix when opening a camera node is denied. The app never runs these commands."""
    parts = ["Vita Link could not open the camera %s (permission denied)." % dev]
    if in_video_group is False:
        parts.append("Your user is not in the video group. Add yourself, then log out and back in "
                     "(opening a new terminal is not enough): sudo usermod -aG video \"$USER\"")
    elif in_video_group is True:
        parts.append("You are already in the video group. If you were added just now, log out and back in so it takes effect.")
    else:
        parts.append("This system has no video group Vita Link could read.")
    parts.append("The other fix is a udev rule that tags only the Vita for the logged-in desktop session (uaccess). "
                 "The installer does not run these. From the Vita Link folder: "
                 "sudo cp 70-vitalink-vitastream.rules /etc/udev/rules.d/ "
                 "&& sudo udevadm control --reload-rules && sudo udevadm trigger "
                 "then unplug the Vita and plug it back in. The same commands are in INSTALL-LINUX.md.")
    return " ".join(parts)


def video_nodes():
    """[(device, name, index)] for every V4L2 node, so a report shows what the host really sees."""
    nodes = []
    for entry in sorted(glob.glob("/sys/class/video4linux/video*")):
        try:
            with open(os.path.join(entry, "name")) as f:
                name = f.read().strip()
        except OSError:
            continue
        try:
            with open(os.path.join(entry, "index")) as f:
                index = f.read().strip()
        except OSError:
            index = "0"
        nodes.append(("/dev/" + os.path.basename(entry), name, index))
    return nodes


def probe_video(context=None):
    context = context or {}
    if not os.path.isdir("/sys/class/video4linux"):
        return [Check("video", "video", SKIP, "no /sys/class/video4linux (not Linux, or no V4L2)")]
    nodes = video_nodes()
    vita = [n for n in nodes if ("psvita" in n[1].lower() or "vitastream" in n[1].lower()) and n[2] == "0"]
    checks = []
    if not nodes:
        checks.append(Check("video", "video device", FAIL, "no V4L2 video devices at all",
                            "plug the Vita in by USB: the plugin provides the camera"))
    elif not vita:
        seen = ", ".join("%s (%s)" % (n[0], n[1]) for n in nodes[:3])
        checks.append(Check("video", "video device", FAIL,
                            "no Vita video node among %d: %s" % (len(nodes), seen),
                            "the Vita is not streaming: is the vitastream plugin loaded? try another USB port"))
    else:
        dev, name, _ = vita[0]
        checks.append(Check("video", "video device", OK, "%s (%s)" % (dev, name)))
        if context.get("streaming"):
            checks.append(Check("capture", "video capture", OK,
                                "streaming at %s fps" % _num(context.get("fps"))))
        else:
            try:
                os.close(os.open(dev, os.O_RDWR | os.O_NONBLOCK))
                checks.append(Check("capture", "video capture", OK, "can open %s" % dev))
            except OSError as exc:
                if exc.errno in (errno.EACCES, errno.EPERM):
                    checks.append(Check("capture", "video capture", FAIL, "no permission to open %s" % dev,
                                        video_permission_repair(dev, user_in_group("video"))))
                elif exc.errno == errno.EBUSY:
                    checks.append(Check("capture", "video capture", WARN, "%s is busy" % dev,
                                        "close other programs using the Vita camera (OBS, mpv, a second Vita Link)"))
                else:
                    checks.append(Check("capture", "video capture", FAIL,
                                        "%s: %s" % (dev, exc.strerror or exc), "replug the Vita"))
    if context.get("capture_error"):
        checks.append(Check("capture-error", "video error", FAIL, str(context["capture_error"]),
                            "the message names the step that failed; see docs/diagnostics.md"))
    return checks


def audio_server_name(info_stdout):
    for line in (info_stdout or "").splitlines():
        if line.lower().startswith("server name:"):
            return line.split(":", 1)[1].strip()
    return ""


def audio_server_kind(server_name):
    """'PipeWire', 'PulseAudio', or '' when the server name does not say."""
    low = (server_name or "").lower()
    if "pipewire" in low:
        return "PipeWire"
    if "pulse" in low:
        return "PulseAudio"
    return ""


def vita_source_name(short_stdout):
    """The Vita source name vitalink_audio.find_source would pick, from `pactl list short sources` text.

    SteamOS wraps the input as alsa_loopback_device.*. A PC's PipeWire or PulseAudio source is
    usually alsa_input.*. Monitors are ignored. The exact Mint name has not been seen on hardware.
    """
    names = []
    for line in (short_stdout or "").splitlines():
        parts = line.split("\t")
        if len(parts) > 1:
            names.append(parts[1])
    vita = [name for name in names if "vitastream" in name.lower() and not name.endswith(".monitor")]
    for prefix in ("alsa_loopback_device.", "alsa_input."):
        for name in vita:
            if name.startswith(prefix):
                return name
    return vita[0] if vita else None


def probe_audio(context=None):
    context = context or {}
    if context.get("audio_enabled") is False:
        return [Check("audio", "audio", SKIP, "audio is off (AUDIO=off or --no-audio)")]
    if not shutil.which("pactl"):
        return [Check("audio", "audio", WARN, "pactl not found",
                      "Vita Link routes the Vita's sound with pactl, on PulseAudio and on PipeWire. "
                      "On Linux Mint or Ubuntu: sudo apt install pulseaudio-utils "
                      "SteamOS already has it. If pactl is installed but cannot reach a server, "
                      "PipeWire also needs its Pulse layer (often the package pipewire-pulse). "
                      "Not checked on a real Mint PC.")]
    info = _run(["pactl", "info"])
    if info is None or info.returncode != 0:
        return [Check("audio", "audio", FAIL, "pactl cannot reach the sound server",
                      "start PipeWire's pulse layer or PulseAudio for your user "
                      "(on SteamOS: log in to the desktop session). pactl info should print a Server Name.")]
    server = audio_server_name(info.stdout)
    kind = audio_server_kind(server)
    sink = ""
    for line in info.stdout.splitlines():
        if line.lower().startswith("default sink:"):
            sink = line.split(":", 1)[1].strip()
    if sink == "auto_null":
        checks = [Check("audio", "audio output", FAIL, "auto_null (Dummy Output): no speakers or headphones in PipeWire",
                        "a system audio problem, not Vita Link (on the Deck usually the speaker amps failing to wake "
                        "after sleep): reboot, or run systemctl --user restart wireplumber pipewire pipewire-pulse")]
    else:
        detail = sink or "no default sink"
        if kind and sink:
            detail = "%s (%s)" % (sink, kind)
        checks = [Check("audio", "audio output", OK if sink else WARN, detail,
                        "" if sink else "pick an output device in the desktop sound settings")]
    sources = _run(["pactl", "list", "short", "sources"])
    found = vita_source_name(sources.stdout) if sources is not None and sources.returncode == 0 else None
    if found:
        detail = "%s (%s)" % (found, kind) if kind else found
        checks.append(Check("audio-source", "vita audio source", OK, detail))
    else:
        where = kind or "PipeWire or PulseAudio"
        checks.append(Check(
            "audio-source", "vita audio source", WARN,
            "the Vita's USB audio is not visible" + ((" on %s" % kind) if kind else ""),
            "Plug the Vita in and wait a few seconds, and check the plugin's speakers setting. "
            "Vita Link looks for a source whose name contains \"vitastream\". "
            "On SteamOS that is usually alsa_loopback_device.*. On %s on a PC it is usually alsa_input.usb-*. "
            "See the names yourself with: pactl list short sources "
            "The exact source name on Linux Mint has not been checked on hardware." % where))
    return checks


REPAIR_REASON = {
    "no-device": "plug the Vita in by USB, or use the Wi-Fi fallback (CONTROLS=wifi)",
    "stock-plugin": "install the vitastream-vitalink plugin: stock vitastream has no input interface",
    "no-permission": "install the uaccess rule from deck/ (see deck/INSTALL-DECK.md), then replug",
    "busy": "quit other Vita Link instances or programs using the Vita",
    "no-pyusb": "reinstall with install-deck.sh (pyusb ships in vendor/)",
    "no-libusb": "install libusb-1.0",
    "lost": "the USB link dropped: replug the Vita",
    "error": "replug the Vita; if it repeats, send this report",
}


def probe_controls(context=None):
    controls = (context or {}).get("controls")
    if controls is None:
        return [Check("controls", "controls", SKIP,
                      "not running: start Vita Link, then open this screen again")]
    active = getattr(controls, "active", "none")
    status = OK if active == "usb" else (WARN if active == "wifi" else FAIL)
    reason = getattr(controls, "usb_reason", "")
    checks = [Check("controls", "controls", status, controls.describe(),
                    "" if active == "usb" else REPAIR_REASON.get(reason, "see docs/diagnostics.md"))]
    sender = getattr(controls, "usb", None)
    if active == "usb" and sender is not None:
        median, longest, rate = sender.write_stats()
        if median is not None:
            detail = "packet writes: median %.1f ms, max %.1f ms, %.0f/s" % (median, longest, rate)
            checks.append(Check("usb-timing", "usb timing", OK if median < 10 else WARN, detail,
                                "" if median < 10 else
                                "another device on the same hub can delay writes; try a direct port"))
    return checks


def probe_config(context=None):
    context = context or {}
    checks = []
    profile = context.get("profile")
    if profile:
        checks.append(Check("mapping", "mapping", OK, str(profile)))
    for problem in list(context.get("map_problems") or [])[:3]:
        checks.append(Check("mapping-problem", "mapping problem", WARN, str(problem),
                            "fix vitalink.conf, or set MAPPING=off to use PROFILE/MAP_*"))
    return checks


PROBES = {
    "platform": probe_platform,
    "python": probe_python,
    "sdl": probe_sdl,
    "usb": probe_usb,
    "video": probe_video,
    "audio": probe_audio,
    "controls": probe_controls,
    "config": probe_config,
}


# --------------------------------------------------------------------------- running
def run_all(context=None, probes=None, only=None):
    """Every probe's checks in a stable order. A probe that raises becomes one failed check.
    `only` restricts the run to those probe keys (used by the tests)."""
    context = dict(context or {})
    chosen = dict(PROBES)
    chosen.update(probes or {})
    keys = [k for k in PROBE_ORDER if only is None or k in only]
    checks = []
    for key in keys:
        probe = chosen.get(key)
        if probe is None:
            continue
        try:
            result = probe(context)
        except Exception as exc:
            checks.append(Check(key, key, FAIL, "the %s check itself failed: %s: %s"
                                % (key, type(exc).__name__, exc), "send this report"))
            continue
        checks.extend(result or [])
    return checks


def summary(checks):
    counts = {OK: 0, WARN: 0, FAIL: 0, SKIP: 0}
    for check in checks:
        counts[check.status] = counts.get(check.status, 0) + 1
    return counts


def verdict(checks):
    worst = max((SEVERITY.get(c.status, 0) for c in checks), default=0)
    return {3: FAIL, 2: WARN, 1: OK, 0: SKIP}[worst]


def format_report(checks, context=None):
    """The long, copyable report. Redacted, because it is meant to be pasted in public."""
    context = context or {}
    counts = summary(checks)
    state = {FAIL: "something is broken", WARN: "it should work, with warnings", OK: "this looks healthy",
             SKIP: "not enough information to judge"}[verdict(checks)]
    lines = ["Vita Link doctor: %s" % state,
             "Vita Link %s on %s" % (context.get("version", "?"), context.get("platform") or platform.platform()),
             "%d ok, %d warning(s), %d failed, %d skipped" % (counts[OK], counts[WARN], counts[FAIL], counts[SKIP]),
             ""]
    for check in checks:
        lines.append("[%s] %s: %s" % (check.status.upper(), check.label, check.detail))
        if check.repair:
            lines.append("        fix: %s" % check.repair)
    lines.append("")
    lines.append("Paste this into a bug report. IP addresses and home folders have been removed.")
    return redact("\n".join(lines), [os.path.expanduser("~")])


def report_lines(checks, max_lines=16, width=64):
    """The short in-app version, most serious first, as (text, status) for the overlay."""
    ordered = sorted(checks, key=lambda c: (-SEVERITY.get(c.status, 0), c.key))
    out = []
    for check in ordered:
        if check.status == SKIP and out:
            continue        # only show skipped checks when nothing else happened
        text = check.text()
        out.append((text if len(text) <= width else text[:width - 2] + "..", check.status))
        if check.repair and check.status in (FAIL, WARN):
            repair = "> " + check.repair
            out.append((repair if len(repair) <= width else repair[:width - 2] + "..", check.status))
        if len(out) >= max_lines:
            out.append(("SELECT+RIGHT OR F7 CLOSES  (--DOCTOR: FULL REPORT)", SKIP))
            break
    return out or [("EVERYTHING CHECKED OUT OK", OK)]


if __name__ == "__main__":
    print(format_report(run_all({"version": "doctor"})))
    sys.exit(0)
