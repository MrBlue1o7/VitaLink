#!/usr/bin/env python3
"""run-lsfg.sh (frame-generation launcher): env set, command passed through intact, settings from the
environment and vitalink.conf, a missing Decky script falls back to a plain start. Uses a fake ~/lsfg that
records its environment, and the app's fps_from_env(). No Deck, no Vulkan, no window.
Run from deck/: python3 tests/test_lsfg_launcher.py"""
import os, stat, subprocess, sys, tempfile
sys.path.insert(0, os.getcwd())

ok = []
def check(name, cond, info=""):
    if not cond:
        print("FAIL", name, info); sys.exit(1)
    ok.append(name)

HERE = os.getcwd()
WRAP = os.path.join(HERE, "run-lsfg.sh")
tmp = tempfile.mkdtemp()
check("run-lsfg.sh exists and is executable", os.access(WRAP, os.X_OK))

# a fake ~/lsfg that behaves like Decky's: sets LSFG_PROCESS, then exec "$@"
fake = os.path.join(tmp, "lsfg")
open(fake, "w").write('#!/bin/bash\nexport LSFG_PROCESS=decky-lsfg-vk\necho "FAKE-LSFG-RAN"\nexec "$@"\n')
os.chmod(fake, 0o755)
conf = os.path.join(tmp, "vitalink.conf")
open(conf, "w").write("")

KEYS = ("LSFG_ZINK", "LSFG_KOPPER_DRI2", "LSFG_FPS", "LSFG_LAUNCHER", "VITALINK_FPS", "VITALINK_LSFG",
        "MESA_LOADER_DRIVER_OVERRIDE", "GALLIUM_DRIVER", "LIBGL_KOPPER_DRI2", "LSFG_PROCESS")

def run(cmd, env=None, conf_text=None, launcher=fake):
    e = {k: v for k, v in os.environ.items() if k not in KEYS}
    e["VITALINK_CONF"] = conf
    if launcher is not None: e["LSFG_LAUNCHER"] = launcher
    e.update(env or {})
    open(conf, "w").write(conf_text or "")
    r = subprocess.run([WRAP] + cmd, env=e, capture_output=True, text=True, timeout=20)
    return r

def envmap(r):
    return dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)

# --- defaults: Zink + KOPPER_DRI2 + 30 fps, through the Decky script, original command run
r = run(["env"])
m = envmap(r)
check("exits 0", r.returncode == 0, r.stderr)
check("Decky script ran", "FAKE-LSFG-RAN" in r.stdout, r.stdout[:200])
check("Zink: MESA_LOADER_DRIVER_OVERRIDE=zink", m.get("MESA_LOADER_DRIVER_OVERRIDE") == "zink", m)
check("Zink: GALLIUM_DRIVER=zink", m.get("GALLIUM_DRIVER") == "zink")
check("LIBGL_KOPPER_DRI2=1 by default", m.get("LIBGL_KOPPER_DRI2") == "1")
check("VITALINK_FPS=30 by default", m.get("VITALINK_FPS") == "30")
check("VITALINK_LSFG marker set", m.get("VITALINK_LSFG") == "1")
check("the Decky script's own env reaches the command", m.get("LSFG_PROCESS") == "decky-lsfg-vk")

# --- the command and its arguments arrive intact (spaces, quotes), exit code is passed on
r = run(["bash", "-c", 'printf "%s|" "$@"; exit 7', "x", "a b", "c'd", '"e"'])
check("arguments pass through intact", r.stdout.split("FAKE-LSFG-RAN\n", 1)[1] == "a b|c'd|\"e\"|", repr(r.stdout))
check("exit code of the command is returned", r.returncode == 7, r.returncode)

# --- settings from vitalink.conf
m = envmap(run(["env"], conf_text="LSFG_ZINK=0\n"))
check("LSFG_ZINK=0 -> no Zink env", "MESA_LOADER_DRIVER_OVERRIDE" not in m and "GALLIUM_DRIVER" not in m and "LIBGL_KOPPER_DRI2" not in m, m)
check("LSFG_ZINK=0 still sets the marker and fps", m.get("VITALINK_LSFG") == "1" and m.get("VITALINK_FPS") == "30")
m = envmap(run(["env"], conf_text="LSFG_KOPPER_DRI2=0\n"))
check("LSFG_KOPPER_DRI2=0 -> zink on, no KOPPER", m.get("MESA_LOADER_DRIVER_OVERRIDE") == "zink" and "LIBGL_KOPPER_DRI2" not in m, m)
m = envmap(run(["env"], conf_text='LSFG_FPS=60   # keep 60\n'))
check("LSFG_FPS=60 from conf (comment ignored)", m.get("VITALINK_FPS") == "60", m.get("VITALINK_FPS"))
m = envmap(run(["env"], conf_text='LSFG_FPS="off"\n'))
check("LSFG_FPS=off -> VITALINK_FPS not set", "VITALINK_FPS" not in m, m.get("VITALINK_FPS"))
m = envmap(run(["env"], conf_text="#LSFG_FPS=60\nAUDIO=on\n"))
check("a commented-out setting is ignored", m.get("VITALINK_FPS") == "30")
m = envmap(run(["env"], conf_text="LSFG_FPS=60\nLSFG_FPS=off\n"))
check("the last conf line wins", "VITALINK_FPS" not in m)
# --- environment wins over conf
m = envmap(run(["env"], env={"LSFG_FPS": "60", "LSFG_ZINK": "0"}, conf_text="LSFG_FPS=off\nLSFG_ZINK=1\n"))
check("environment beats vitalink.conf", m.get("VITALINK_FPS") == "60" and "MESA_LOADER_DRIVER_OVERRIDE" not in m, m)
# --- vitalink.conf with unrelated lines is fine (VITALINK_ARGS="--smooth", AUDIO=on ...)
m = envmap(run(["env"], conf_text='VITA_IP=192.168.1.100\nVITALINK_ARGS="--smooth"\nAUDIO=on\n'))
check("unrelated conf lines are harmless", m.get("MESA_LOADER_DRIVER_OVERRIDE") == "zink")

# --- missing Decky script: Vita Link still starts, plainly (no Zink, no marker)
r = run(["env"], launcher=os.path.join(tmp, "nope"))
m = envmap(r)
check("missing Decky script: command still runs", r.returncode == 0 and "PATH" in m, r.stderr)
check("missing Decky script: no Zink, no marker, no fake run", "MESA_LOADER_DRIVER_OVERRIDE" not in m and "VITALINK_LSFG" not in m and "FAKE-LSFG-RAN" not in r.stdout)
check("missing Decky script: says why on stderr", "starting without frame generation" in r.stderr, r.stderr)
nonexec = os.path.join(tmp, "plain"); open(nonexec, "w").write("#!/bin/bash\nexec \"$@\"\n")
r = run(["env"], launcher=nonexec)
check("non-executable Decky script is treated as missing", "starting without frame generation" in r.stderr and r.returncode == 0)

# --- no command: usage, exit 2
r = run([])
check("no command -> usage and exit 2", r.returncode == 2 and "usage" in r.stderr)

# --- the Steam form: run-lsfg.sh <launch wrapper> ... -- "<run-vitalink.sh>" (a command with its own args)
r = run(["bash", "-c", 'echo "$0 $1 $2"', "wrapper", "--", "/home/deck/VitaLink-next/run-vitalink.sh"])
check("Steam-style command line runs", "wrapper -- /home/deck/VitaLink-next/run-vitalink.sh" in r.stdout, r.stdout)

# --- the app side: VITALINK_FPS
import vitalink_app as app
check("fps_from_env 30", app.fps_from_env({"VITALINK_FPS": "30"}) == 30)
check("fps_from_env 60", app.fps_from_env({"VITALINK_FPS": " 60 "}) == 60)
check("fps_from_env unset/other -> None", app.fps_from_env({}) is None and app.fps_from_env({"VITALINK_FPS": "45"}) is None
      and app.fps_from_env({"VITALINK_FPS": ""}) is None and app.fps_from_env({"VITALINK_FPS": "off"}) is None)
check("gl_renderer_string never raises without a context", isinstance(app.gl_renderer_string(), str))

# --- shipped files: installer makes it executable, the conf example documents the settings
inst = open(os.path.join(HERE, "install-deck.sh")).read()
check("install-deck.sh chmods run-lsfg.sh", '"$DEST/run-lsfg.sh"' in inst)
ex = open(os.path.join(HERE, "vitalink.conf.example")).read()
check("vitalink.conf.example documents LSFG_FPS / LSFG_ZINK / LSFG_KOPPER_DRI2",
      all(k in ex for k in ("#LSFG_FPS=", "#LSFG_ZINK=", "#LSFG_KOPPER_DRI2=")))
check("package.sh would ship it (it excludes only tests and itself)", "--exclude=tests --exclude=package.sh" in open(os.path.join(HERE, "package.sh")).read())

print("OK: %d checks" % len(ok))
