#!/usr/bin/env python3
# Vita Link audio routing (v0.3). MIT License, see LICENSE.
# Plays the Vita's USB audio (vitastream) through the Deck's speakers ONLY while Vita Link runs:
#   start  -> remove any leftover/manual vitastream loopback, then load module-loopback (source -> default sink)
#   every 2 s -> Vita plugged in later? load it. Unplugged? PipeWire drops the module (source_dont_move); we notice.
#   quit / SIGTERM / SIGHUP / crash -> unload. Even a hard kill is covered by a tiny watcher process,
#   and by the state file that the next start cleans up.
# Uses only `pactl` (PipeWire's pulse layer) as the normal user. No root, nothing system-wide.
import json, os, shutil, subprocess, sys, threading, time

MARK = "VitaLinkAudio"           # put in the loopback's stream properties so we can recognise ours
SOURCE_KEY = "vitastream"        # USB audio from devnoname120's vitastream plugin

def _pactl(*args, timeout=3.0):
    r = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError("pactl %s: %s" % (" ".join(args), (r.stderr or r.stdout).strip()[:200]))
    return r.stdout

def list_loopbacks():
    """[(module_id, args)] for every module-loopback currently loaded."""
    out = []
    for line in _pactl("list", "short", "modules").splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[1] == "module-loopback":
            out.append((parts[0], parts[2] if len(parts) > 2 else ""))
    return out

def find_source(key=SOURCE_KEY, allow_monitor=False):
    """Name of the Vita's audio source, or None. SteamOS wraps every ALSA input in an
    'alsa_loopback_device.*' node; prefer that (it is what the desktop sees), else the raw ALSA input."""
    names = [l.split("\t")[1] for l in _pactl("list", "short", "sources").splitlines() if "\t" in l]
    names = [n for n in names if key in n.lower() and (allow_monitor or not n.endswith(".monitor"))]
    for prefix in ("alsa_loopback_device.", "alsa_input."):
        for n in names:
            if n.startswith(prefix):
                return n
    return names[0] if names else None

NULL_SINKS = ("auto_null", "")   # PipeWire's placeholder when there is no real output at all

def default_sink():
    """The sound server's default sink name ('' if unknown)."""
    for line in _pactl("info").splitlines():
        if line.lower().startswith("default sink:"):
            return line.split(":", 1)[1].strip()
    return ""

def no_output(sink):
    """True when there is nothing real to play to (e.g. 'auto_null' = Dummy Output: the Deck's
    speaker amps failed to wake after sleep and PipeWire dropped the speaker sink)."""
    return (sink or "").strip() in NULL_SINKS

def vita_capture_ptr(key=SOURCE_KEY, root="/proc/asound"):
    """(state, hw_ptr) of the Vita's USB capture in ALSA, or None. Read-only. hw_ptr only moves when the
    Vita really sends audio packets, so RUNNING with a frozen hw_ptr = the Deck is listening but the
    Vita's plugin is sending nothing (its audio start failed on the Vita side)."""
    try:
        with open(os.path.join(root, "cards")) as f:
            cards = f.read().splitlines()
    except OSError:
        return None
    for line in cards:
        head = line.split("]")[0]
        if "[" in head and key in head.lower():
            idx = head.split("[")[0].strip()
            path = os.path.join(root, "card%s" % idx, "pcm0c", "sub0", "status")
            try:
                with open(path) as f:
                    st = dict((k.strip(), v.strip()) for k, v in (l.split(":", 1) for l in f if ":" in l))
                return st.get("state", "closed"), int(st.get("hw_ptr", "0") or 0)
            except (OSError, ValueError):
                return ("closed", 0)
    return None

SILENT_AFTER_S = 6.0     # capture RUNNING but no packets for this long -> "no-data"

# Crunchy audio right after plugging the Vita in, clean after restarting Vita Link: the first loopback
# is linked while the Vita's USB audio is still starting (the plugin retries its start with backoff),
# so PipeWire's follower sees a burst ("front:2c: follower delay:656 target:384 ... resync") and the
# loopback's rate adaption settles on a bad estimate. Restarting Vita Link = loading the loopback
# again on a steady stream. Do that once by ourselves: SETTLE_RELOAD_S after the first packets flow.
SETTLE_RELOAD_S = 3.0

HEARTBEAT_STALE_S = 10   # the app touches its state file every poll; older than this = the app is gone

def watcher_script(mid, state_path, stale_s=HEARTBEAT_STALE_S, interval_s=2):
    """Shell loop that unloads our loopback when Vita Link dies without cleaning up (kill -9, Steam
    closing the game). It watches the state file's heartbeat, not a pid, so it works across Steam's
    process tree and pid namespaces: clean exit = state file removed (nothing to do); state file stale =
    app gone (unload); state file now names another module = a newer Vita Link owns it (leave)."""
    q = "'" + state_path.replace("'", "'\\''") + "'"
    return ('st=%s; mid=%s; '
            'while [ -f "$st" ] && grep -qF \'"module": "%s"\' "$st" 2>/dev/null; do '
            '  age=$(( $(date +%%s) - $(stat -c %%Y "$st" 2>/dev/null || echo 0) )); '
            '  if [ "$age" -gt %d ]; then '
            '    pactl list short modules | grep -q "^$mid[[:space:]]module-loopback.*%s" && pactl unload-module "$mid"; '
            '    rm -f "$st"; exit 0; '
            '  fi; '
            '  sleep %s; '
            'done') % (q, mid, mid, stale_s, MARK, interval_s)

class AudioRoute:
    def __init__(self, state_path, latency_ms=30, enabled=True, key=SOURCE_KEY, sink=None, log=None, poll_s=2.0, allow_monitor=False,
                 settle_s=SETTLE_RELOAD_S):
        self.state_path, self.latency, self.enabled, self.key = state_path, int(latency_ms), enabled, key
        self.sink, self.log, self.poll_s, self.allow_monitor = sink, log or (lambda m: None), poll_s, allow_monitor
        self.module = None; self.source = None; self.watcher = None; self.watcher_kind = None
        self.loaded_sink = None      # default sink when the loopback was loaded (v0.5.1)
        self.out_sink = None
        self.proc_root = "/proc/asound"
        self._ptr = None; self._ptr_t = None; self._silent_logged = False
        self.settle_s = float(settle_s or 0)
        self.settled = False         # the one settle reload done for this source (reset on unplug)
        self.flowing_since = None    # monotonic time the Vita's packets were first seen moving
        self._settle_ptr = None
        self.status = "off" if not enabled else "starting"
        self.lock = threading.RLock(); self._stop = threading.Event(); self.thread = None

    # -- state file (survives crashes)
    def _save(self):
        try:
            with open(self.state_path, "w") as f:
                json.dump({"module": self.module, "source": self.source, "pid": os.getpid(), "t": time.time()}, f)
        except OSError:
            pass
    def _clear_state(self):
        try: os.remove(self.state_path)
        except OSError: pass

    def cleanup_stale(self):
        """Unload loopbacks left by an earlier crash (state file) and any other loopback from the Vita
        source (e.g. one loaded by hand) so audio never plays twice."""
        removed = []
        for mid, args in list_loopbacks():
            # module ids get reused by PipeWire, so never trust a bare id: it must be ours (MARK)
            # or come from the Vita source
            if self.key in args.lower() or MARK in args:
                try: _pactl("unload-module", mid); removed.append(mid)
                except RuntimeError as e: self.log("audio: could not unload %s: %s" % (mid, e))
        self._clear_state()
        if removed: self.log("audio: removed leftover loopback module(s) %s" % ", ".join(removed))
        return removed

    def _load(self, source):
        args = ["load-module", "module-loopback", "source=%s" % source, "latency_msec=%d" % self.latency,
                "source_dont_move=true",
                "sink_input_properties=media.name=%s node.description=Vita-audio" % MARK,
                "source_output_properties=media.name=%s" % MARK]
        if self.sink: args.insert(3, "sink=%s" % self.sink)
        mid = _pactl(*args).strip()
        self.module, self.source = mid, source
        self.loaded_sink = self.sink or self.out_sink
        self._save(); self._spawn_watcher(mid)
        self.log("audio: loopback %s loaded from %s (%d ms)" % (mid, source, self.latency))

    def _spawn_watcher(self, mid):
        """Detached helper: if this process dies without cleaning up (even kill -9), unload the module.
        v0.5.2: run it as a transient systemd --user unit, outside Steam's process tree - in Game Mode
        Steam's reaper kills every process the game started (the old watcher too) when it closes the
        game, which left the Vita's audio playing on the Deck. Falls back to a detached sh."""
        script = watcher_script(mid, self.state_path)
        quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.watcher = None
        if shutil.which("systemd-run"):
            unit = "vitalink-audio-watch-%d-%s-%d" % (os.getpid(), mid, int(time.time()))
            try:
                r = subprocess.run(["systemd-run", "--user", "--quiet", "--collect", "--unit", unit, "sh", "-c", script],
                                   timeout=5, **quiet)
                if r.returncode == 0:
                    self.watcher_kind = "systemd"
                    return
            except (OSError, subprocess.TimeoutExpired):
                pass
        try:
            self.watcher = subprocess.Popen(["sh", "-c", script], start_new_session=True, **quiet)
            self.watcher_kind = "sh"
        except OSError:
            self.watcher_kind = None

    def heartbeat(self):
        """Tell the watcher we are alive (state file mtime)."""
        if self.module:
            try: os.utime(self.state_path, None)
            except OSError: pass

    def _unload(self):
        mid, self.module = self.module, None
        if self.watcher:
            try: self.watcher.kill()
            except OSError: pass
            self.watcher = None
        if mid:
            try:
                if any(m == mid for m, _ in list_loopbacks()):
                    _pactl("unload-module", mid); self.log("audio: loopback %s unloaded" % mid)
            except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
                self.log("audio: unload failed: %s" % e)
        self._clear_state()

    def tick(self):
        """One poll step (also callable directly in tests)."""
        with self.lock:
            if not self.enabled or self._stop.is_set():
                return
            try:
                if self.module and not any(m == self.module for m, _ in list_loopbacks()):
                    self.log("audio: loopback %s went away (Vita unplugged?)" % self.module)
                    self.module = None; self._clear_state()
                    if self.watcher:
                        try: self.watcher.kill()
                        except OSError: pass
                        self.watcher = None
                src = find_source(self.key, self.allow_monitor)
                if not self.sink:
                    out = default_sink()
                    if out != self.out_sink:
                        if no_output(out):
                            self.log("audio: no real output device (default sink %r = Dummy Output). The Deck's "
                                     "speakers/headphones are missing from PipeWire: a system audio problem, not the "
                                     "Vita. Reboot, or: systemctl --user restart wireplumber pipewire pipewire-pulse" % out)
                        elif self.out_sink is not None:
                            self.log("audio: output device now %s" % out)
                        self.out_sink = out
                    # loaded onto the Dummy Output, and a real output is back: load again so it plays there
                    if self.module and no_output(self.loaded_sink) and not no_output(out):
                        self._unload()
                if self.module and src != self.source:
                    self._unload()
                if not src:
                    self.settled, self.flowing_since, self._settle_ptr = False, None, None   # unplugged: settle again next time
                if src and not self.module:
                    self._load(src)
                self.settle_tick()
                self.heartbeat()
                if not self.sink and no_output(self.out_sink):
                    self.status = "no-output"
                elif self.module and self.vita_silent():
                    self.status = "no-data"
                else:
                    self.status = "on" if self.module else "waiting"
            except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
                self.status = "error"; self.log("audio: %s" % e)

    def settle_tick(self, now=None):
        """Once per plug-in: when the Vita's packets have been flowing for settle_s, load the loopback
        again so its rate adaption starts on a steady stream (what restarting Vita Link did by hand)."""
        if not self.settle_s or self.settled or not self.module:
            return False
        now = time.monotonic() if now is None else now
        cur = vita_capture_ptr(self.key, self.proc_root)
        if not cur or cur[0] != "RUNNING":
            self._settle_ptr = None; self.flowing_since = None
            return False
        if self._settle_ptr is None:
            self._settle_ptr = cur[1]
            return False
        if cur[1] == self._settle_ptr:
            return False
        if self.flowing_since is None:
            self.flowing_since = now
        self._settle_ptr = cur[1]
        if now - self.flowing_since < self.settle_s:
            return False
        source = self.source
        self.settled = True
        self.log("audio: Vita audio steady for %.0f s: reloading the loopback once (clean start after plug-in)" % self.settle_s)
        self._unload()
        self._load(source)
        return True

    def vita_silent(self, now=None):
        """True when the Vita's USB capture has been RUNNING with no new packets for SILENT_AFTER_S."""
        now = time.monotonic() if now is None else now
        cur = vita_capture_ptr(self.key, self.proc_root)
        if not cur or cur[0] != "RUNNING":
            self._ptr = None; self._ptr_t = None
            return False
        if self._ptr is None or cur[1] != self._ptr:
            if self._ptr is not None and self._silent_logged:
                self.log("audio: the Vita is sending sound again"); self._silent_logged = False
            self._ptr, self._ptr_t = cur[1], now
            return False
        if now - self._ptr_t < SILENT_AFTER_S:
            return False
        if not self._silent_logged:
            self.log("audio: the Deck is listening but the Vita sends NO audio packets (ALSA hw_ptr stuck at %d). "
                     "Vita side: the plugin's audio start failed - see ux0:data/vitastream_diag.txt on the Vita" % cur[1])
            self._silent_logged = True
        return True

    def start(self):
        if not self.enabled:
            return self
        try: self.cleanup_stale()
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as e: self.log("audio: cleanup: %s" % e)
        def loop():
            while not self._stop.is_set():
                self.tick(); self._stop.wait(self.poll_s)
        self.thread = threading.Thread(target=loop, daemon=True, name="vitalink-audio"); self.thread.start()
        return self

    def stop(self):
        self._stop.set()
        with self.lock:
            if self.enabled:
                self._unload()
            self.status = "off"

if __name__ == "__main__":
    # Self-test without the Vita and without making any sound: two silent null sinks stand in for
    # "the Vita source" and "the speakers". Usage: python3 vitalink_audio.py --selftest
    if sys.argv[1:] != ["--selftest"]:
        print(__doc__ or "usage: vitalink_audio.py --selftest"); sys.exit(2)
    st = "/tmp/vitalink-audio-selftest.state"; logs = []
    a_id = _pactl("load-module", "module-null-sink", "sink_name=vltest_vitastream_src",
                  "sink_properties=node.description=VLtest-fake-vitastream").strip()
    b_id = _pactl("load-module", "module-null-sink", "sink_name=vltest_out",
                  "sink_properties=node.description=VLtest-out").strip()
    ok = True
    def check(name, cond):
        global ok
        ok &= bool(cond); print(("PASS " if cond else "FAIL ") + name, flush=True)
    try:
        key = "vltest_vitastream_src"
        def ours(): return [m for m, a in list_loopbacks() if key in a]
        r = AudioRoute(st, 30, key=key, sink="vltest_out", log=logs.append, poll_s=0.3, allow_monitor=True)
        # a stray 'manual' loopback must be removed at start
        manual = _pactl("load-module", "module-loopback", "source=%s.monitor" % key, "sink=vltest_out").strip()
        removed = r.cleanup_stale()
        check("manual loopback removed at start", manual in removed and manual not in [m for m, _ in list_loopbacks()])
        r.start(); time.sleep(1.0)
        check("our loopback loaded", r.module and r.module in ours() and r.status == "on")
        check("state file written", os.path.exists(st))
        r.stop()
        check("unloaded on stop", not ours() and not os.path.exists(st))
        # crash simulation: child loads a loopback then gets kill -9; watcher must clean up
        code = ("import sys,time; sys.path.insert(0,%r); import vitalink_audio as v; "
                "r=v.AudioRoute(%r,30,key=%r,sink='vltest_out',poll_s=0.3,allow_monitor=True).start(); time.sleep(30)") % (
                os.path.dirname(os.path.abspath(__file__)), st, key)
        p = subprocess.Popen([sys.executable, "-c", code]); time.sleep(1.5)
        check("child loaded loopback", len(ours()) == 1)
        p.kill(); p.wait(); time.sleep(3.5)
        check("kill -9: watcher unloaded it", not ours())
        # stale state file from a crash with no watcher
        mid = _pactl("load-module", "module-loopback", "source=%s.monitor" % key, "sink=vltest_out",
                     "sink_input_properties=media.name=%s" % MARK).strip()
        other = _pactl("load-module", "module-loopback", "source=vltest_out.monitor", "sink=vltest_out").strip()
        with open(st, "w") as f: json.dump({"module": other}, f)   # stale id now pointing at someone else's module
        r2 = AudioRoute(st, 30, key="no-such-source", sink="vltest_out", poll_s=0.3); r2.cleanup_stale()
        left = [m for m, _ in list_loopbacks()]
        check("crash leftover (ours) cleaned", mid not in left)
        check("unrelated loopback with a reused id left alone", other in left)
        _pactl("unload-module", other)
        # unplug: source disappears -> module goes away -> status waiting; replug -> reloaded
        r3 = AudioRoute(st, 30, key=key, sink="vltest_out", log=logs.append, poll_s=0.3, allow_monitor=True).start(); time.sleep(0.8)
        _pactl("unload-module", a_id); time.sleep(1.2)
        check("unplug -> no loopback, waiting", not ours() and r3.status == "waiting")
        a_id = _pactl("load-module", "module-null-sink", "sink_name=vltest_vitastream_src").strip(); time.sleep(1.2)
        check("replug -> loopback again", len(ours()) == 1 and r3.status == "on")
        r3.stop(); check("final stop clean", not ours())
    finally:
        for m, a in list_loopbacks():
            if "vltest" in a: _pactl("unload-module", m)
        for m in (a_id, b_id):
            try: _pactl("unload-module", m)
            except RuntimeError: pass
    print("\n".join("  log: " + l for l in logs))
    print("SELFTEST", "OK" if ok else "FAILED"); sys.exit(0 if ok else 1)
