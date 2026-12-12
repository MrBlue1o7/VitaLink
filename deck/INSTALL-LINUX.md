# Vita Link on a Linux PC

Vita Link can run on a normal x86_64 Linux computer, not only on a Steam Deck. Linux Mint is the
first desktop this was written for. The installer is the same `install-deck.sh` the Deck uses (the
name stays, because the docs and CI already call it that). It copies Vita Link into your home
folder. It does not ask for a password and it does not change the system.

A Steam Deck install is unchanged. This page is the extra reading for a PC.

**Not checked on a real Mint PC yet.** The commands below are the ones the project expects. If one
of them does not match your Mint version, the doctor (`python3 ~/VitaLink/vitalink_app.py --doctor`)
is the thing to trust, and please say what it printed.

## Install

You need the release archive `vitalink-<version>-x86_64.tar.gz` (or a git checkout) and Python 3.8
or newer. Mint's Python is expected to be new enough. That has not been confirmed on hardware.

```sh
tar xzf vitalink-<version>-x86_64.tar.gz
./VitaLink-<version>/install-deck.sh
```

Read the lines it prints. If something is missing, it tells you the command to run. Run that
command yourself, in a terminal, then run the installer again. The installer will not run it for you.

When it finishes, **Vita Link** is in your application menu. You can also start it with:

```sh
~/VitaLink/run-vitalink.sh
```

Plug the Vita in with a data cable before you launch. The overlay should show video. Keyboard
controls work without Steam: arrow keys are the D-pad, Z X C V are Cross Circle Square Triangle,
WASD and IJKL are the sticks. Close the window to quit. A gamepad works once Linux shows it as a
controller.

Mirror mode and `run-lsfg.sh` (frame generation) are Steam Deck features. On a PC they are skipped,
with a line in the log and a note in the doctor. Video, audio and controls are the parts that run here.

## If the installer says something is missing

These are the commands it may ask you to run. They need your password. Type them yourself.

Python (only if it said Python was missing or too old):

```sh
sudo apt install python3
```

The window library, only if you are not using a release archive (a release already bundles SDL).
From a git checkout:

```sh
python3 -m pip install --user PySDL2==0.9.17 pysdl2-dll==2.32.10
```

USB controls. Video still works without this. Wi-Fi controls (vitacompanion, port 1338) also work
without it.

```sh
sudo apt install libusb-1.0-0
```

The Vita's sound. `pactl` is the tool Vita Link uses. It works with PulseAudio and with PipeWire.

```sh
sudo apt install pulseaudio-utils
```

If your Mint uses PipeWire and `pactl info` cannot reach a server, the Pulse compatibility layer is
usually a separate package:

```sh
sudo apt install pipewire-pulse
```

Which of those two your Mint already has is **unverified**. `pactl info` prints `Server Name:`.
If that line mentions PipeWire, you are on PipeWire. If it says PulseAudio and does not mention
PipeWire, you are on PulseAudio.

## Camera permission (only if the doctor says it cannot open the video node)

Linux may refuse to open `/dev/video*` until your user is allowed to. Two ways, either is enough.
Try the udev rule first: it only matches the Vita.

From the folder you installed (usually `~/VitaLink`):

```sh
sudo cp ~/VitaLink/70-vitalink-vitastream.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger
```

Unplug the Vita and plug it back in.

The rule tags the Vita with `uaccess`, which lets the person logged in at the desktop open it.
The file is `70-vitalink-vitastream.rules`. It matches USB device 054c:1337 and nothing else.

The other way is the `video` group. This is wider: it covers every camera, not only the Vita.

```sh
sudo usermod -aG video "$USER"
```

Log out and back in (a new terminal is not enough). Then start Vita Link again.

To remove the udev rule later:

```sh
sudo rm /etc/udev/rules.d/70-vitalink-vitastream.rules
sudo udevadm control --reload-rules
```

## USB controls permission (only if the overlay stays on NET OK)

Wired controls use libusb on the Vita's vendor interface. The Deck guide already says this may
need the same udev rule, and that it is **unverified** even on a Deck. On a PC it is unverified
too. The commands are the copy, reload and trigger lines above. Wi-Fi controls keep working while
you sort that out: set `CONTROLS=wifi` in `~/VitaLink/vitalink.conf` if you want to force them.

## What this page does not do

- It does not install packages for you.
- It does not turn on Mirror or frame generation. Those stay on the Steam Deck.
- It has not been walked through on a Mint machine with a Vita plugged in. Please run
  `--doctor` and keep the report if something differs.
