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
        "MESA_LOADER_DRIVER_OVERRIDE", "GALLIUM_DRIVER", "LIBGL_KOPPER_DRI2", "LSFG_PROCESS",
        "LSFG_FIFO", "LSFG_MULTIPLIER", "LSFG_PACED", "LSFG_DEBUG", "LSFG_CONFIG", "LSFG_PRIVATE_CONFIG",
        "VITALINK_PACED", "VITALINK_LSFG_DEBUG", "VITALINK_LSFG_INFO", "VK_LOADER_DEBUG", "MESA_DEBUG", "LIBGL_DEBUG")
XDG = os.path.join(tmp, "xdg")                      # nothing under here unless a test makes it
PRIV = os.path.join(tmp, "private.toml")

# These checks pin Deck behavior. Point os-release at SteamOS so the v0.6 platform
# gate leaves frame generation on, the same as a real Deck. A non-Deck skip is
# tested further down.
STEAMOS_OS = os.path.join(tmp, "os-release-steamos")
open(STEAMOS_OS, "w").write("NAME=SteamOS\nID=steamos\n")

def run(cmd, env=None, conf_text=None, launcher=fake):
    e = {k: v for k, v in os.environ.items() if k not in KEYS}
    e["VITALINK_CONF"] = conf
    e["XDG_CONFIG_HOME"] = XDG                      # never read or write the real ~/.config/lsfg-vk
    e["LSFG_PRIVATE_CONFIG"] = PRIV
    e["VITALINK_OS_RELEASE"] = STEAMOS_OS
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
r = run(["bash", "-c", 'echo "$0 $1 $2"', "wrapper", "--", "/home/deck/VitaLink-test/run-vitalink.sh"])
check("Steam-style command line runs", "wrapper -- /home/deck/VitaLink-test/run-vitalink.sh" in r.stdout, r.stdout)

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
pk = open(os.path.join(HERE, "package.sh")).read()
check("package.sh ships tracked files only, minus tests and itself", "ls-files" in pk and "-e '^tests/' -e '^package" in pk)
check("run-lsfg.sh is a tracked file (so package.sh ships it)", subprocess.run(["git", "-C", HERE, "ls-files", "--error-unmatch", "run-lsfg.sh"], capture_output=True).returncode == 0)

# =============================================================================================================
# v0.5.3: private lsfg config (fifo), multiplier override, pacing and debug switches
# =============================================================================================================
import hashlib
def sha(path): return hashlib.sha256(open(path, "rb").read()).hexdigest()
plugin_conf = os.path.join(XDG, "lsfg-vk", "conf.toml")
os.makedirs(os.path.dirname(plugin_conf))
PLUGIN_TEXT = """version = 1

[global]
current_profile = "decky-lsfg-vk"
dll = "/x/Lossless.dll"
no_fp16 = false

[[game]]
# Plugin-managed game entry (default profile)
exe = "decky-lsfg-vk"
multiplier = 2
flow_scale = 0.8
experimental_present_mode = "mailbox"
dxvk_frame_rate = 30
enable_zink = true

[[game]]
exe = "other-game"
multiplier = 3
"""
open(plugin_conf, "w").write(PLUGIN_TEXT)
before = sha(plugin_conf)

r = run(["env"])
m = envmap(r)
check("fifo: LSFG_CONFIG points at the private copy", m.get("LSFG_CONFIG") == PRIV, m.get("LSFG_CONFIG"))
priv = open(PRIV).read()
check("fifo: mailbox replaced by fifo in the first profile", priv.count('experimental_present_mode = "fifo"') == 2 and "mailbox" not in priv, priv)
check("fifo: a profile without the key gets it added", priv.split('exe = "other-game"')[1].count("experimental_present_mode") == 1, priv)
check("fifo: every other setting is kept", all(x in priv for x in ('current_profile = "decky-lsfg-vk"', "flow_scale = 0.8",
      "dxvk_frame_rate = 30", "enable_zink = true", "multiplier = 3", "multiplier = 2", 'dll = "/x/Lossless.dll"')))
check("fifo: the plugin's own config is untouched", sha(plugin_conf) == before)
check("fifo: info line for last-run.log", "private copy" in m.get("VITALINK_LSFG_INFO", "") and "fifo" in m["VITALINK_LSFG_INFO"], m.get("VITALINK_LSFG_INFO"))
check("fifo: a leftover temp file is not left behind", not [f for f in os.listdir(tmp) if f.startswith("private.toml.tmp")])
check("paced on by default: VITALINK_PACED=1, no debug", m.get("VITALINK_PACED") == "1" and "VITALINK_LSFG_DEBUG" not in m and "VK_LOADER_DEBUG" not in m, m)

# rerun is idempotent and does not stack lines
r = run(["env"]); check("fifo: rerun does not stack lines", open(PRIV).read().count('"fifo"') == 2)

# multiplier override
m = envmap(run(["env"], env={"LSFG_MULTIPLIER": "3"}))
priv = open(PRIV).read()
check("multiplier override applies to every profile, none duplicated", [l for l in priv.splitlines() if l.startswith("multiplier")] == ["multiplier = 3", "multiplier = 3"], priv)
check("multiplier override says so", "multiplier 3" in m["VITALINK_LSFG_INFO"])
m = envmap(run(["env"], env={"LSFG_MULTIPLIER": "banana"}))
check("a bad multiplier is ignored", "multiplier = 2" in open(PRIV).read() and "multiplier banana" not in m["VITALINK_LSFG_INFO"])
r = run(["env"], env={"LSFG_MULTIPLIER": "1"})
check("multiplier 1 is rejected too", "ignored" in r.stderr, r.stderr)
check("conf-file LSFG_MULTIPLIER works", "multiplier = 4" in (run(["env"], conf_text="LSFG_MULTIPLIER=4\n") and open(PRIV).read()))

# LSFG_FIFO=0: plugin's config used as is
os.remove(PRIV)
m = envmap(run(["env"], env={"LSFG_FIFO": "0"}))
check("LSFG_FIFO=0: no LSFG_CONFIG, no private file", "LSFG_CONFIG" not in m and not os.path.exists(PRIV), m.get("LSFG_CONFIG"))

# an LSFG_CONFIG already in the environment is the source, and itself is not changed
alt = os.path.join(tmp, "alt.toml"); open(alt, "w").write(PLUGIN_TEXT.replace("0.8", "0.5")); alt_sha = sha(alt)
m = envmap(run(["env"], env={"LSFG_CONFIG": alt}))
check("LSFG_CONFIG from the environment is the source", "flow_scale = 0.5" in open(PRIV).read() and m["LSFG_CONFIG"] == PRIV and sha(alt) == alt_sha)

# source missing / lsfg-vk 2 style / unwritable output / same path
os.remove(PRIV)
m = envmap(run(["env"], env={"LSFG_CONFIG": os.path.join(tmp, "missing.toml")}))
check("missing source: no private file, says so, command still runs", not os.path.exists(PRIV) and "not readable" in m["VITALINK_LSFG_INFO"] and m.get("LSFG_CONFIG") == os.path.join(tmp, "missing.toml"))
v2 = os.path.join(tmp, "v2.toml"); open(v2, "w").write('version = 2\n[[profile]]\nname = "x"\nmultiplier = 2\n'); v2_sha = sha(v2)
m = envmap(run(["env"], env={"LSFG_CONFIG": v2}))
check("lsfg-vk 2 style config is left alone", not os.path.exists(PRIV) and "no [[game]]" in m["VITALINK_LSFG_INFO"] and sha(v2) == v2_sha)
m = envmap(run(["env"], env={"LSFG_PRIVATE_CONFIG": os.path.join(tmp, "no-such-dir", "x.toml")}))
check("unwritable output: falls back to the plugin's config, still runs", "could not write" in m["VITALINK_LSFG_INFO"] and m.get("LSFG_CONFIG") is None and sha(plugin_conf) == before, m.get("VITALINK_LSFG_INFO"))
m = envmap(run(["env"], env={"LSFG_PRIVATE_CONFIG": plugin_conf}))
check("output path equal to the plugin's file: refuses to touch it", sha(plugin_conf) == before and "not touching" in m["VITALINK_LSFG_INFO"])
check("the plugin's file was never changed by any run above", sha(plugin_conf) == before)

# pacing and debug switches
m = envmap(run(["env"], env={"LSFG_PACED": "0"}))
check("LSFG_PACED=0 -> VITALINK_PACED=0", m.get("VITALINK_PACED") == "0")
m = envmap(run(["env"], conf_text="LSFG_DEBUG=1\n"))
check("LSFG_DEBUG=1 turns on app lines and loader/Mesa logging", m.get("VITALINK_LSFG_DEBUG") == "1" and "layer" in m.get("VK_LOADER_DEBUG", "") and m.get("MESA_DEBUG") == "1", m)
m = envmap(run(["env"], env={"LSFG_DEBUG": "0"}))
check("LSFG_DEBUG=0 leaves logging alone", "VITALINK_LSFG_DEBUG" not in m and "VK_LOADER_DEBUG" not in m)

# the plain launcher never gets any of it: run-lsfg.sh is the only place these are set
check("run-vitalink.sh knows nothing about frame generation (feature is off unless run-lsfg.sh is used)",
      "LSFG" not in open(os.path.join(HERE, "run-vitalink.sh")).read())
ex = open(os.path.join(HERE, "vitalink.conf.example")).read()
check("conf example documents the new settings", all(k in ex for k in ("#LSFG_FIFO=", "#LSFG_MULTIPLIER=", "#LSFG_PACED=", "#LSFG_DEBUG=")))

# Not a Deck: the command still runs, with none of the frame-generation environment.
mint = os.path.join(tmp, "os-release-mint")
open(mint, "w").write('NAME="Linux Mint"\nID=linuxmint\nID_LIKE=ubuntu\n')
r = run(["env"], env={"VITALINK_OS_RELEASE": mint})
m = envmap(r)
check("not SteamOS: the command still runs", r.returncode == 0 and "PATH" in m, r.stderr)
check("not SteamOS: no Zink, no marker, Decky script not used",
      "MESA_LOADER_DRIVER_OVERRIDE" not in m and "VITALINK_LSFG" not in m and "FAKE-LSFG-RAN" not in r.stdout, m)
check("not SteamOS: the log says frame generation is a Steam Deck feature",
      "Steam Deck feature" in r.stderr and "not SteamOS" in r.stderr, r.stderr)

print("OK: %d checks" % len(ok))
