#!/usr/bin/env python3
"""Pins install-deck.sh: a reinstall keeps the user's settings, and a side-by-side
copy removes only its own old Mirror menu entry.

Same contract as the installer steps in .github/workflows/ci.yml. From deck/:

  python3 tests/test_installer_settings.py

Needs python3 and PySDL2, the same as CI. Uses a throwaway HOME. Does not touch
the real home directory.
"""
import os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DECK = os.path.dirname(HERE)
SCRIPT = os.path.join(DECK, "install-deck.sh")

ok = []


def check(name, cond, info=""):
    assert cond, "%s FAILED %s" % (name, info)
    ok.append(name)


def run_install(home, dest=None, extra_env=None):
    env = os.environ.copy()
    env["HOME"] = home
    env.pop("VITALINK_DEST", None)
    # HOME is thrown away, so a --user pip install would vanish with it. Give the
    # child the same module path this process can already import (CI installs
    # PySDL2 into the interpreter's site-packages, which is on that path).
    env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    if dest:
        env["VITALINK_DEST"] = dest
    if extra_env:
        env.update(extra_env)
    # A leftover keep-file from another run must not land in this HOME.
    keep = "/tmp/vitalink.conf.keep"
    if os.path.exists(keep):
        os.remove(keep)
    return subprocess.run([SCRIPT], env=env, capture_output=True, text=True, timeout=60)


# ---------------------------------------------------------------- 1. settings survive a reinstall
home = tempfile.mkdtemp(prefix="vitalink-inst-")
try:
    dest = os.path.join(home, "VitaLink")
    os.makedirs(dest)
    with open(os.path.join(dest, "vitalink.conf"), "w", encoding="utf-8") as f:
        f.write("VITA_IP=192.0.2.10\n# mine\nPROFILE=shooter\n")
    result = run_install(home)
    check("installer exits 0 when python and SDL are present", result.returncode == 0, result.stderr[-500:] + result.stdout[-500:])
    conf = open(os.path.join(dest, "vitalink.conf"), encoding="utf-8").read()
    check("PROFILE=shooter is kept", any(line == "PROFILE=shooter" for line in conf.splitlines()), conf)
    check("the user's comment is kept", "# mine" in conf)
    check("CONTROLS= is added when it was missing", "\nCONTROLS=" in ("\n" + conf), conf)
    desktop = os.path.join(home, ".local", "share", "applications", "vitalink.desktop")
    check("the app menu entry is installed and executable", os.path.isfile(desktop) and os.access(desktop, os.X_OK))
    check("no separate Mirror menu entry",
          not os.path.exists(os.path.join(home, ".local", "share", "applications", "vitalink-mirror.desktop")))
    check("Mirror mode code is still installed", os.path.isfile(os.path.join(dest, "vitalink_mirror_mode.py")))
    check("the doctor module is still installed", os.path.isfile(os.path.join(dest, "vitalink_doctor.py")))
    shown = subprocess.run([sys.executable, os.path.join(dest, "vitalink_app.py"), "--print-map"],
                           capture_output=True, text=True, timeout=30)
    check("--print-map still runs", shown.returncode == 0, shown.stderr[-400:])
    doctor = subprocess.run([sys.executable, os.path.join(dest, "vitalink_app.py"), "--doctor"],
                            capture_output=True, text=True, timeout=30)
    check("--doctor still prints a report", "Vita Link doctor" in doctor.stdout, doctor.stdout[-400:])
finally:
    shutil.rmtree(home, ignore_errors=True)

# ---------------------------------------------------------------- 2. only this copy's old Mirror menu entry is removed
home = tempfile.mkdtemp(prefix="vitalink-inst-")
try:
    apps = os.path.join(home, ".local", "share", "applications")
    os.makedirs(apps)
    side = os.path.join(home, "VitaLink-test")
    with open(os.path.join(apps, "vitalink-mirror-VitaLink-test.desktop"), "w", encoding="utf-8") as f:
        f.write('Exec=python3 "%s/VitaLink-test/vitalink_mirror.py"\n' % home)
    with open(os.path.join(apps, "vitalink-mirror.desktop"), "w", encoding="utf-8") as f:
        f.write('Exec=python3 "%s/VitaLink/vitalink_mirror.py"\n' % home)
    result = run_install(home, dest=side)
    check("side-by-side install exits 0", result.returncode == 0, result.stderr[-500:] + result.stdout[-500:])
    check("this copy's old Mirror entry is gone",
          not os.path.exists(os.path.join(apps, "vitalink-mirror-VitaLink-test.desktop")))
    check("another copy's Mirror entry is left alone",
          os.path.exists(os.path.join(apps, "vitalink-mirror.desktop")))
    check("the side-by-side menu entry exists",
          os.path.isfile(os.path.join(apps, "vitalink-VitaLink-test.desktop"))
          and os.access(os.path.join(apps, "vitalink-VitaLink-test.desktop"), os.X_OK))
    check("the old Mirror desktop template is not left in the install",
          not os.path.exists(os.path.join(side, "vitalink-mirror.desktop.in")))
finally:
    shutil.rmtree(home, ignore_errors=True)

print("installer settings: %d checks passed" % len(ok))
