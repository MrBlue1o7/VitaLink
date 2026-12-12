#!/usr/bin/env python3
"""Platform gate: SteamOS keeps Mirror and frame generation; other Linux skips them.

From deck/:  SDL_VIDEODRIVER=dummy python3 tests/test_platform.py

The ID=steamos rule matches run-vitalink.sh (grep -qi '^ID=steamos').
"""
import os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DECK = os.path.dirname(HERE)
sys.path.insert(0, DECK)
sys.path.insert(0, os.path.join(DECK, "vendor"))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import vitalink_platform as plat
import vitalink_doctor as doc

ok = []


def check(name, cond, info=""):
    assert cond, "%s FAILED %s" % (name, info)
    ok.append(name)


def write_release(text):
    handle = tempfile.NamedTemporaryFile("w", delete=False, prefix="os-release-")
    handle.write(text)
    handle.close()
    return handle.name


# ---------------------------------------------------------------- 1. the same rule as the shell
check("ID=steamos", plat.is_steamos(write_release("NAME=SteamOS\nID=steamos\n")))
check("ID=SteamOS any case", plat.is_steamos(write_release("ID=SteamOS\n")))
check("quoted ID is not a match (grep would not match it either)",
      not plat.is_steamos(write_release('ID="steamos"\n')))
check("linuxmint is not SteamOS", not plat.is_steamos(write_release('NAME="Linux Mint"\nID=linuxmint\n')))
check("ubuntu is not SteamOS", not plat.is_steamos(write_release("ID=ubuntu\n")))
check("a missing file is not SteamOS", not plat.is_steamos(os.path.join(tempfile.gettempdir(), "no-such-os-release")))
check("a comment or other key does not count",
      not plat.is_steamos(write_release("# ID=steamos\nID_LIKE=steamos\n")))

check("deck-only features are mirror and frame generation",
      plat.deck_only_features() == ["mirror", "lsfg"])
check("video is not deck-only", plat.deck_feature_allowed("video") is True)

steam = write_release("ID=steamos\n")
mint = write_release("ID=linuxmint\n")
os.environ["VITALINK_OS_RELEASE"] = steam
check("SteamOS allows mirror and lsfg",
      plat.deck_feature_allowed("mirror") and plat.deck_feature_allowed("lsfg"))
os.environ["VITALINK_OS_RELEASE"] = mint
check("a PC allows neither",
      not plat.deck_feature_allowed("mirror") and not plat.deck_feature_allowed("lsfg"))
line = plat.skip_line("mirror")
check("the skip line names the feature and says the rest still works",
      "Mirror mode" in line and "Steam Deck" in line and "unchanged" in line, line)
check("lsfg skip line is its own sentence", "frame generation" in plat.skip_line("lsfg"))

# ---------------------------------------------------------------- 2. doctor note
os.environ["VITALINK_OS_RELEASE"] = mint
note = doc.probe_platform({})
check("doctor on a PC skips deck-only features and tells you that is normal",
      len(note) == 1 and note[0].status == doc.SKIP and "not SteamOS" in note[0].detail
      and "Linux PC" in note[0].repair and "Mirror" in note[0].detail, note[0].detail)
os.environ["VITALINK_OS_RELEASE"] = steam
note = doc.probe_platform({})
check("doctor on SteamOS says the features stay available",
      note[0].status == doc.OK and "SteamOS" in note[0].detail and note[0].repair == "", note[0].detail)

# ---------------------------------------------------------------- 3. the app does not start Mirror off a Deck
import warnings
warnings.filterwarnings("ignore")
import vitalink_app as app

class FakeMirror:
    def __init__(self):
        self.started = False
        self.on = False
    def start(self):
        self.started = True
        self.on = True
        return True
    def stop(self):
        self.on = False
        return True

def bare_app():
    application = app.App.__new__(app.App)
    application.a = type("A", (), {"experimental_mirror": True})()
    application.mirror = FakeMirror()
    application.mirror_on = False
    application.logger = None
    application.toast, application.toast_until = "", 0.0
    application.mapper = None
    return application

os.environ["VITALINK_OS_RELEASE"] = mint
application = bare_app()
application.toggle_mirror(1.0)
check("PC: Select+R1 does not start Mirror", application.mirror.started is False and application.mirror_on is False)
check("PC: the toast says it is a Deck feature", "STEAM DECK" in application.toast, application.toast)

os.environ["VITALINK_OS_RELEASE"] = steam
application = bare_app()
# start_mirror on a real App does more than the fake; call the gate the way toggle does.
# With the flag on and SteamOS, toggle reaches start_mirror, which needs more of App.
# Pin the gate itself: allowed, so toggle gets past the skip. Use a mapper to stop there.
application.mapper = object()
application.toggle_mirror(2.0)
check("Deck: Mirror is not refused for being off-Deck", "STEAM DECK" not in application.toast)
check("Deck: an open mapper still blocks Mirror (unchanged)", application.mirror.started is False)

# A worker that is already running can still be stopped on a PC.
os.environ["VITALINK_OS_RELEASE"] = mint
application = bare_app()
application.mirror_on = True
application.mirror.on = True
stopped = []
application.stop_mirror = lambda now: stopped.append(now)
application.toggle_mirror(3.0)
check("PC: a Mirror that is already on can still be stopped", stopped == [3.0])

# ---------------------------------------------------------------- 4. launching vitalink_mirror.py directly
env = os.environ.copy()
env["VITALINK_OS_RELEASE"] = mint
env["SDL_VIDEODRIVER"] = "dummy"
direct = subprocess.run([sys.executable, os.path.join(DECK, "vitalink_mirror.py"), "--source", "test"],
                        cwd=DECK, env=env, capture_output=True, text=True, timeout=20)
check("PC: vitalink_mirror.py exits 0 without starting", direct.returncode == 0, direct.stderr[-400:])
check("PC: vitalink_mirror.py prints the skip line",
      "Steam Deck feature" in direct.stdout and "Mirror mode" in direct.stdout, direct.stdout)

print("platform: %d checks passed" % len(ok))
