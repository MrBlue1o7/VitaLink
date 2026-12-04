"""Mirror as a mode of Vita Link (v0.5.3): the Deck's screen on the Vita.

In Steam Game Mode only one "game" is in front, so Mirror cannot live inside Vita Link's window:
choosing Mirror starts a headless worker (`vitalink_mirror.py --headless`) as its own systemd
user unit, outside Steam's process tree, and Vita Link's window then closes back to Steam.
The worker keeps running while a game is played and stops when:
  - Vita Link is opened again and Mirror is toggled off (View/Select + R1, or F9),
  - the Vita holds SELECT + START for 2 s,
  - the Vita is unplugged / the link dies for a few seconds.
Stopping is `systemctl --user stop vitalink-mirror` (SIGTERM; the worker puts the Vita's
interface back to alt 0 and removes its virtual gamepad). One fixed unit name means there is
never more than one worker and nothing is left behind (`--collect`).
Without systemd-run (plain desktop, CI) the worker is a detached process with a pid file."""
import os, signal, subprocess, sys, time

UNIT = "vitalink-mirror"


class MirrorWorker:
    def __init__(self, here, python=None, log=None, run=subprocess.run, popen=subprocess.Popen, which=None,
                 source="pipewire", size="480x272", fps=30):
        self.here, self.python = here, python or sys.executable
        self.log = log or (lambda m: None)
        self._run, self._popen = run, popen
        if which is None:
            import shutil
            which = shutil.which
        self.which = which
        self.source, self.size, self.fps = source, size, fps
        self.pid_path = os.path.join(here, ".mirror-worker.pid")
        self.log_path = os.path.join(here, "mirror-worker.log")
        self.status_path = os.path.join(here, ".mirror-status")
        self.last_error = ""

    def command(self):
        return [self.python, os.path.join(self.here, "vitalink_mirror.py"), "--headless", "--exit-on-unplug",
                "--status-file", self.status_path, "--source", self.source, "--size", self.size, "--fps", str(self.fps)]

    def _systemd(self):
        return bool(self.which("systemd-run")) and bool(self.which("systemctl"))

    def _sh(self, args, timeout=10):
        try:
            return self._run(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            self.last_error = str(e)
            return None

    def _pid(self):
        try:
            with open(self.pid_path) as f:
                pid = int(f.read().split()[0])
            try:
                if os.waitpid(pid, os.WNOHANG)[0] == pid:   # our own exited child (detached fallback)
                    return None
            except ChildProcessError:
                pass
            os.kill(pid, 0)
            return pid
        except (OSError, ValueError, IndexError):
            return None

    def running(self):
        if self._systemd():
            r = self._sh(["systemctl", "--user", "is-active", "--quiet", UNIT])
            if r is not None and r.returncode == 0:
                return True
        return self._pid() is not None

    def start(self):
        """True when a worker is running afterwards. The caller must have released the Vita's
        USB interface and stopped the V4L2 capture first."""
        if self.running():
            return True
        try: os.unlink(self.status_path)
        except OSError: pass
        cmd = self.command()
        if self._systemd():
            self._sh(["systemctl", "--user", "reset-failed", UNIT])      # a previous crashed run
            # sh -c only adds the log redirection; exec keeps one process in the unit
            args = ["systemd-run", "--user", "--unit", UNIT, "--collect", "--quiet",
                    "--property=KillSignal=SIGTERM", "--property=TimeoutStopSec=5",
                    "--setenv=PYTHONUNBUFFERED=1", "/bin/sh", "-c",
                    'exec "$@" >> "%s" 2>&1' % self.log_path, "sh"] + cmd
            r = self._sh(args, timeout=15)
            if r is not None and r.returncode == 0:
                self.log("mirror: worker started (systemd user unit %s)" % UNIT)
                return True
            self.last_error = (r.stderr.decode("utf-8", "replace").strip() if r is not None and r.stderr else
                               self.last_error) or "systemd-run failed"
            self.log("mirror: systemd-run failed (%s); starting it detached" % self.last_error)
        try:
            with open(self.log_path, "ab") as out:
                p = self._popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True,
                                env=dict(os.environ, PYTHONUNBUFFERED="1"))
            with open(self.pid_path, "w") as f:
                f.write("%d\n" % p.pid)
            self.log("mirror: worker started (detached pid %d)" % p.pid)
            return True
        except OSError as e:
            self.last_error = str(e)
            self.log("mirror: could not start the worker: %s" % e)
            return False

    def status(self):
        """(state, detail): state is starting / running / failed / stopped / None (no status yet)."""
        try:
            with open(self.status_path) as f:
                line = f.read().strip()
        except OSError:
            return None, ""
        state, _, detail = line.partition(" ")
        return state or None, detail

    def stop(self, timeout=6.0):
        """Stops the worker and waits until it has released the Vita. True when none is left."""
        if self._systemd():
            self._sh(["systemctl", "--user", "stop", UNIT], timeout=timeout + 2)
        pid = self._pid()
        if pid is not None:
            try: os.kill(pid, signal.SIGTERM)
            except OSError: pass
            end = time.monotonic() + timeout
            while time.monotonic() < end and self._pid() is not None:
                time.sleep(0.1)
            if self._pid() is not None:
                try: os.kill(pid, signal.SIGKILL)
                except OSError: pass
        try: os.unlink(self.pid_path)
        except OSError: pass
        left = self.running()
        self.log("mirror: worker %s" % ("still running!" if left else "stopped"))
        return not left
