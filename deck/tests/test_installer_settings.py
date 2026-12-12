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
    check("a PC is pointed at INSTALL-LINUX.md and not told to add a Non-Steam game",
          "INSTALL-LINUX.md" in result.stdout and "Add a Non-Steam Game" not in result.stdout, result.stdout[-600:])
    check("the Linux guide was copied into the install",
          os.path.isfile(os.path.join(dest, "INSTALL-LINUX.md")))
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

# ---------------------------------------------------------------- 3. the script never runs sudo, and a missing tool does not abort
script = open(SCRIPT, encoding="utf-8").read()
for lineno, line in enumerate(script.splitlines(), 1):
    stripped = line.strip()
    if "sudo" not in stripped or stripped.startswith("#"):
        continue
    echo_at, sudo_at = stripped.find("echo"), stripped.find("sudo")
    check("sudo is only inside an echo, line %d" % lineno, echo_at != -1 and echo_at < sudo_at, line)
check("a missing pactl is explained in plain English", "pactl was not found" in script)
guide = open(os.path.join(DECK, "INSTALL-LINUX.md"), encoding="utf-8").read()
check("the Linux guide writes out the udev commands",
      "sudo cp ~/VitaLink/70-vitalink-vitastream.rules" in guide and "udevadm control --reload-rules" in guide
      and "usermod -aG video" in guide)
check("the Linux guide says the installer does not run them", "does not ask for a password" in guide)

home = tempfile.mkdtemp(prefix="vitalink-inst-")
try:
    bindir = os.path.join(home, "bin")
    os.makedirs(bindir)
    fake = os.path.join(bindir, "python3")
    with open(fake, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\ncase \" $*\" in\n  *'-V'*|*'--version'*) echo 'Python 3.6.9'; exit 0 ;;\nesac\nexit 1\n")
    os.chmod(fake, 0o755)
    dest = os.path.join(home, "VitaLink")
    os.makedirs(dest)
    with open(os.path.join(dest, "vitalink.conf"), "w", encoding="utf-8") as f:
        f.write("PROFILE=shooter\n# mine\n")
    result = run_install(home, extra_env={"PATH": bindir + ":/usr/bin:/bin"})
    check("an old Python does not abort the install", result.returncode == 0, result.stderr[-400:] + result.stdout[-400:])
    check("an old Python gets a plain fix", "too old" in result.stdout and "sudo apt install python3" in result.stdout)
    kept = open(os.path.join(dest, "vitalink.conf"), encoding="utf-8").read()
    check("settings are still kept when Python is too old", "PROFILE=shooter" in kept and "# mine" in kept)
finally:
    shutil.rmtree(home, ignore_errors=True)

home = tempfile.mkdtemp(prefix="vitalink-inst-")
try:
    # CI installs PySDL2 into the interpreter's site-packages, so clearing
    # PYTHONPATH or PYTHONNOUSERSITE still leaves a working import. A stub
    # package earlier on the path makes `import sdl2` fail for real. The
    # installer must then say how to install it, and still exit 0.
    hide = os.path.join(home, "hide-sdl")
    os.makedirs(os.path.join(hide, "sdl2"))
    with open(os.path.join(hide, "sdl2", "__init__.py"), "w", encoding="utf-8") as f:
        f.write("raise ImportError('sdl2 hidden so the installer check can be tested')\n")
    parent_path = os.pathsep.join(p for p in sys.path if p)
    result = run_install(home, extra_env={"PYTHONPATH": hide + os.pathsep + parent_path})
    check("missing SDL does not abort the install", result.returncode == 0, result.stderr[-400:] + result.stdout[-800:])
    check("missing SDL says how to install it",
          "PySDL2 did not load" in result.stdout and "PySDL2==0.9.17" in result.stdout, result.stdout)
    check("missing SDL does not claim SDL loaded",
          "SDL " not in result.stdout.split("PySDL2 did not load", 1)[0], result.stdout)
finally:
    shutil.rmtree(home, ignore_errors=True)

home = tempfile.mkdtemp(prefix="vitalink-inst-")
try:
    osrel = os.path.join(home, "os-release")
    with open(osrel, "w", encoding="utf-8") as f:
        f.write("NAME=SteamOS\nID=steamos\n")
    result = run_install(home, extra_env={"VITALINK_OS_RELEASE": osrel})
    check("SteamOS still gets the Steam library step", result.returncode == 0 and "Add a Non-Steam Game" in result.stdout,
          result.stdout[-400:])
finally:
    shutil.rmtree(home, ignore_errors=True)

print("installer settings: %d checks passed" % len(ok))
