# Vita Link

Play your PS Vita on the Steam Deck over a single USB cable.

Vita Link shows the Vita's screen full screen on the Deck, plays its sound
through the Deck's speakers or headphones, and sends the Deck's controls back to
the Vita over the same cable. It is made of two parts:

- **Vita Link** (`deck/`): a small Python/SDL2 app for SteamOS.
- **[vitastream-vitalink](https://github.com/MrBlue1o7/vitastream-vitalink)**
  (`vita-plugin/`): a fork of devnoname120's
  [vitastream](https://github.com/devnoname120/vitastream) kernel plugin that
  adds a USB input interface.

![Vita Link status overlay over live Vita video](docs/images/overlay-pocket-mortys.png)

*Vita Link with the status overlay open (IP address redacted).*

## Features

- **USB video** from the Vita's UVC stream, scaled to fit the Deck (sharp or smooth scaling).
- **USB audio** routed to the Deck's current output only while Vita Link is open, about 30 ms buffer.
- **Wired controls** through the plugin's vendor endpoint, with automatic Wi-Fi fallback through vitacompanion.
- **Full Vita input:** buttons, both sticks, front touch (Deck touchscreen or trackpad cursor) and rear touch
  (triggers and stick clicks by default).
- **Remapping:** `default`, `shooter` and `classic` profiles, per-button overrides, screen-tap bindings,
  and anything set in Steam Input.
- **Video modes:** FULL, SMOOTH and 30 FPS, switchable in-game with Select+B and remembered.
- **Vita screen off while streaming**, backlight only: no lock screen, and it lights again by itself
  when Vita Link quits or the cable is pulled.
- **Status overlay** with transport, frame rate and frame-gap statistics.
- **"Why isn't it working?" doctor** (Select + D-pad Right, or `--doctor`): checks SDL, libusb, the
  Vita's USB device and input interface, the plugin version, video, audio and controls, and prints a
  repair step for each. The report is redacted, so it can be pasted into an issue.
- **Visual control mapper** (Select + D-pad Up) and an optional, off-by-default
  [frame generation launcher](#frame-generation-optional-off-by-default) for Decky LSFG-VK.

Mirror mode (the Deck's screen on the Vita) is **not part of this release**; see
[Not in this release](#not-in-this-release-mirror-mode).

## Quick start

Early release, tested on one setup so far (see [Compatibility](#compatibility)). You need a Vita with
HENkaku/Ensō and taiHEN, a Steam Deck, and a USB-C hub or adapter with a data cable for the Vita
(see [Requirements](#requirements)). On the Deck, **Desktop Mode** is where you type commands: hold the
power button and choose **Switch to Desktop**.

1. **Vita:** install [vitacompanion 1.11](https://github.com/devnoname120/vitacompanion/releases/tag/1.11).
2. **Vita plugin:** download `vitastream_vitalink.skprx` from
   [vitastream-vitalink v2.3-vl2](https://github.com/MrBlue1o7/vitastream-vitalink/releases/tag/v2.3-vl2)
   and copy it to `ur0:tai/` with VitaShell (Select for USB mode). Under `*KERNEL` in `ur0:tai/config.txt`
   add `ur0:tai/vitastream_vitalink.skprx`, comment out any `vitastream.skprx` or `udcd_uvc.skprx` line,
   and reboot the Vita. Hold **L** at power-on to skip plugins if it ever misbehaves.
3. **Deck, in Desktop Mode:** download `vitalink-<version>-x86_64.tar.gz` (and `SHA256SUMS`) from the
   [releases](https://github.com/MrBlue1o7/VitaLink/releases) (choose the newest release). Check it with
   `sha256sum -c SHA256SUMS`, then run `tar xzf vitalink-<version>-x86_64.tar.gz` and
   `./VitaLink-<version>/install-deck.sh`, replacing `<version>` with the version you downloaded.
4. **Steam:** *Games > Add a Non-Steam Game to My Library*, tick **Vita Link**, plug the Vita in
   (USB-C hub or adapter, data cable), launch it from Steam and pick the **Gamepad with Mouse Trackpad**
   template. The overlay (Select + Y) should say `USB OK`; if it says `NET OK`, see the udev note below.
5. **Something wrong?** Press Select + D-pad Right for the doctor, or run
   `~/VitaLink/vitalink_app.py --doctor`. To uninstall, see [How do I uninstall?](#how-do-i-uninstall).

## How it works

![Architecture](docs/images/architecture.svg)

The plugin presents the Vita as one USB device with UVC video, UAC1 audio and a
vendor interface for input. SteamOS's own drivers take video and audio. Vita
Link claims the input interface with libusb and sends a 64-byte state packet on
every change, plus a keepalive every 100 ms. The plugin injects the input through
vitacompanion and releases everything if packets stop for 250 ms. See
[docs/protocol.md](docs/protocol.md) and [docs/design.md](docs/design.md).

## Requirements

**PS Vita**
- Firmware 3.60 tested; 3.61-3.74 expected, not device-tested; with HENkaku/Ensō and taiHEN
- [vitastream-vitalink](https://github.com/MrBlue1o7/vitastream-vitalink/releases) plugin, loaded instead
  of stock vitastream (stock vitastream works for video and audio, with Wi-Fi controls only)
- [vitacompanion](https://github.com/devnoname120/vitacompanion) 1.11, required for all controls
  (USB and Wi-Fi)

**Steam Deck**
- SteamOS 3 with its stock Python 3 (3.8 or newer; CI tests 3.11), libusb-1.0 and PipeWire
- A USB-C hub or adapter and a cable for the Vita (micro-USB on the Vita Slim)
- The Vita on the same Wi-Fi network, only if you want the Wi-Fi control fallback

## Compatibility

| Component | Tested | Not yet tested |
|---|---|---|
| Vita model | PS Vita Slim (PCH-2000) | PS Vita 1000 (OLED), PS TV |
| Firmware | 3.60, Ensō, taiHEN | 3.61-3.74 (expected, not device-tested; 3.65 has a user report only) |
| Input injection | vitacompanion 1.11 | other vitacompanion versions (the plugin refuses unknown ABIs) |
| Host | Steam Deck, SteamOS 3.9.5 | Steam Deck OLED, other SteamOS versions, desktop Linux |
| Connection | USB-C hub + micro-USB cable | direct USB-C to micro-USB cable, other hubs |

The table above is the maintainer's own setup. Runtime results are collected separately, with an
evidence level per row, in [docs/compatibility.md](docs/compatibility.md); that page also explains why
it is not the same thing as the plugin's static firmware coverage.

## Installation

### 1. Vita

1. Install [vitacompanion 1.11](https://github.com/devnoname120/vitacompanion/releases/tag/1.11) if you have not already
   (its release has `vitacompanion.suprx` and `vitacompanion_kernel.skprx`; follow that project's README).
2. Download `vitastream_vitalink.skprx` from
   [vitastream-vitalink v2.3-vl2](https://github.com/MrBlue1o7/vitastream-vitalink/releases/tag/v2.3-vl2)
   (check it against that release's `SHA256SUMS`).
3. Copy it to `ur0:tai/` with [VitaShell](https://github.com/TheOfficialFloW/VitaShell):
   - **USB:** in VitaShell press Select to start USB mode, then copy the file from your computer into `ur0:tai/`.
   - **FTP:** in VitaShell press Start, turn FTP on, and upload the file to `ur0:tai/` with an FTP client.
4. In `ur0:tai/config.txt`, under `*KERNEL`, add `ur0:tai/vitastream_vitalink.skprx` and remove or
   comment out any `vitastream.skprx` or `udcd_uvc.skprx` line. Load only one of them.
5. Reboot the Vita.

If the Vita ever fails to boot after a plugin change, hold **L** while powering on to skip plugins, then fix
`config.txt` with VitaShell. See [Safety and uninstall](#safety-and-uninstall).

### 2. Steam Deck

1. Download the release archive, `vitalink-<version>-x86_64.tar.gz`, from the
   [releases](https://github.com/MrBlue1o7/VitaLink/releases).
2. In Desktop Mode, open **Konsole** (the terminal app, in the application launcher) in the folder where
   you saved the archive, and run, with the version you downloaded:
   ```sh
   tar xzf vitalink-<version>-x86_64.tar.gz
   ./VitaLink-<version>/install-deck.sh
   ```
   Everything goes into `~/VitaLink`. Nothing system-wide is changed, so SteamOS updates do not remove it.
3. In Steam, choose **Games > Add a Non-Steam Game to My Library**, tick **Vita Link** and add it.
4. Launch it from Steam and pick the **Gamepad with Mouse Trackpad** controller template.
5. **Wired controls and udev (unverified):** if the overlay says `NET OK` instead of `USB OK`, the Deck may
   not be allowed to open the Vita's USB device. Installing the udev rule below (needs `sudo`; type your own
   password) is the fix in the instructions, but it has only been checked on the maintainer's Deck, so
   whether a stock install needs it is **unverified**. See
   [INSTALL-DECK.md](deck/INSTALL-DECK.md#v04-controls-over-the-usb-cable).

Full details: [deck/INSTALL-DECK.md](deck/INSTALL-DECK.md).

### Linux PC (x86_64, Linux Mint first)

The same `install-deck.sh` installs into your home folder on a normal Linux PC. It never runs
`sudo`. If Python, SDL, libusb or `pactl` is missing, it prints the command to fix that and
continues. Root steps (the udev rule, the `video` group) are written out for you in
[deck/INSTALL-LINUX.md](deck/INSTALL-LINUX.md).

This path is new and **has not been tried on a real Mint PC with a Vita**. Mirror mode and frame
generation (`run-lsfg.sh`) stay Steam Deck features: on a PC they are skipped, with a log line and
a doctor note. Video, audio and controls are what you get.

## Controls

| Deck | Vita |
|---|---|
| A / B / X / Y | Cross / Circle / Square / Triangle |
| L1 / R1 | L / R |
| D-pad, sticks, Start | D-pad, sticks, Start |
| Select (tap) | Select |
| Touchscreen | Front touch (up to 3 fingers) |
| Right trackpad click | Front touch at the cursor |
| L2 / R2 | Rear touch upper-left / upper-right |
| L3 / R3 | Rear touch lower-left / lower-right |
| Select + X | PS button |
| Select + Y | Status overlay |
| Select + A | Sharp / smooth scaling |
| Select + B | Video mode: FULL / SMOOTH / 30 FPS |
| Select + D-pad Down | Vita screen off / on |
| Select + D-pad Up | **Visual control mapper** (v0.5) |
| Select + D-pad Left | Deck touchscreen drives the Vita front / rear touch (v0.5) |
| Select + D-pad Right | **Doctor:** why isn't it working? (v0.5, F7 on a keyboard) |
| Hold Select + Start (1.5 s) | Quit (works everywhere, including the mapper) |

### Visual control mapper (v0.5)

Press **Select + D-pad Up** (F5 on a keyboard). You get a picture of the Vita, front and rear. Pick a Vita
input, press the Deck control that should drive it, and press **Menu** to save. Vita inputs that nothing
drives pulse amber, a small Deck outline shows which Deck control is used, and everything you press lights
up live, with the exact stick values sent to the Vita. A = bind, X = clear, Y = front/rear, L1/R1 = undo/redo,
B = back. Nothing is sent to the Vita while the mapper is open.

![Visual mapper](docs/images/mapper/mapper-live.png)

Saved mappings go to `~/VitaLink/mappings/<name>.json` and replace `PROFILE`/`MAP_*`. Set `MAPPING=off` in
`vitalink.conf` to go back to them. Design notes: [docs/controls-mapper.md](docs/controls-mapper.md).

## Configuration

Settings live in `~/VitaLink/vitalink.conf`. The installer keeps your file on
updates and adds new settings with defaults.

| Setting | Values | Default | Notes |
|---|---|---|---|
| `VITA_IP` | IP address | example value | Vita's Wi-Fi address, for Wi-Fi controls only |
| `CONTROLS` | `auto`, `usb`, `wifi` | `auto` | `auto` uses USB when the plugin is present |
| `PROFILE` | `default`, `shooter`, `classic` | `default` | `shooter` puts Vita L/R on the triggers |
| `MAP_<button>` | Vita target(s) | none | e.g. `MAP_RT=r1`, `MAP_R3="front:1700,900"`, `MAP_RB="r1+rear-ur"` |
| `MAPPING` | name, `off` | last saved | visual-mapper profile to use; `off` = `PROFILE`/`MAP_*` |
| `TOUCHSCREEN` | `front`, `rear` | `front` | what the Deck touchscreen drives on the Vita |
| `MOUSE` | `touch`, `right-stick` | `touch` | mouse/trackpad cursor as touch or as the Vita right stick |
| `ANTI_DEADZONE` | 0-0.9 | `0` | Vita stick starts moving at this fraction (for games with a big deadzone) |
| `STICK_OUTER` | 0.5-1.0 | `1.0` | how far the Deck stick must go for a full Vita push |
| `AUDIO` | `on`, `off` | `on` | Vita sound on the Deck while Vita Link is open |
| `AUDIO_LATENCY_MS` | ms | `30` | lower means less delay, too low crackles |
| `VIDEO_FPS` / `VIDEO_SIZE` | `30`/`60`, `WxH` | `60`, `960x544` | Select+B overrides and remembers |
| `VIDEO_REMEMBER` | `0`, `1` | `1` | remember the last Select+B mode |
| `VITA_SCREEN` | `auto`, `on`, `off` | `auto` | `auto` turns the backlight off once video shows |
| `WIFI_SAVER` | `0`, `1` | `0` | lighter Wi-Fi traffic for online games |
| `VITALINK_LOG` | `0`, `1` | `0` | log commands to `~/VitaLink/vitalink.log` |
| `VITALINK_ARGS` | command-line flags | `--smooth` | e.g. `--no-vsync` |

Run `~/VitaLink/vitalink_app.py --help` for all command-line options, or
`--print-map` to see the button mapping in effect.

## Performance

### Video modes

The data rates below are **calculated** from the frame format (NV12, 1.5 bytes
per pixel), not measured.

| Mode | Resolution | Target | Video data rate |
|---|---|---|---|
| FULL | 960x544 | 60 FPS | 47.0 MB/s |
| 896x504 | 896x504 | 60 FPS | 40.6 MB/s |
| SMOOTH | 864x488 | 60 FPS | 37.9 MB/s |
| 30 FPS | 960x544 | 30 FPS | 23.5 MB/s |

896x504 is a size upstream vitastream already offers (it describes it as "almost" 60 FPS).
Set it with `VIDEO_SIZE=896x504` in `vitalink.conf` or `--capture 896x504`. It is not in the
Select+B cycle yet (that still goes FULL → SMOOTH → 30 FPS).

Upstream vitastream measured a sustained video ceiling of about **45.0 MB/s**
over the Vita's USB link ([measurement notes](https://github.com/devnoname120/vitastream/blob/main/docs/usb-ceiling-2026-09-19.md),
on a Mac host, where 960x544 capture reached 52-57 FPS depending on the port).
FULL needs slightly more than that, so it cannot hold a steady 60 FPS; 896x504, SMOOTH
and 30 FPS fit within it. On the Deck, one overlay reading in FULL mode showed
51 FPS (the screenshot above, Vita Link 0.1). One run of the bench on a Steam Deck
(2026-12-04, 8 s per mode, one game on screen; one run, raw output not included) delivered **49.2 FPS in FULL, 60.1 FPS in SMOOTH and
30.0 FPS in 30 FPS mode**, with frame gaps of 20.3, 16.7 and 33.4 ms. The *distinct* (changed)
frames in that run were only 25-30 a second in every mode: the game on the Vita was drawing about
30 new pictures a second, so most of the 49 or 60 delivered frames were repeats. What counts is the
game's own frame rate. To measure your own, close Vita Link and run
`python3 ~/VitaLink/vitalink_videobench.py` (use your install folder), which prints frames per second,
distinct frames per second and frame-gap statistics for each mode.

[docs/benchmarks.md](docs/benchmarks.md) holds the reference rig, the same numbers labelled
calculated / measured on one setup / reproduced, and a template for contributing a run of your own.

### Latency and battery

| Measurement | Result | How to measure |
|---|---|---|
| Wi-Fi controls, command round trip | median about 7 ms, spikes of 150-460 ms | vitacompanion acknowledgement time, shown as ACK in the overlay (measured during development on home Wi-Fi; raw data not included) |
| USB controls, Deck to Vita | not yet measured | with `VITA_SCREEN=on`, film the Deck's buttons and the Vita's own screen together with a 240 FPS camera and count frames from press to reaction; repeat with `CONTROLS=wifi` to compare |
| Video, Vita to Deck screen | not yet measured | film a running timer on the Vita screen next to its picture on the Deck (with `VITA_SCREEN=on`) and compare |
| Deck battery drain | not yet measured | on battery, log `cat /sys/class/power_supply/BAT1/power_now` (µW) every 10 s for 30 minutes with Vita Link running, and again idle, then compare |

### Frame generation (optional, off by default)

Decky LSFG-VK (Lossless Scaling frame generation) can double a 30 FPS picture to 60 on the Deck's
60 Hz screen. It is **off unless you start Vita Link through `run-lsfg.sh`**; the normal launcher,
`run-vitalink.sh`, never reads any of these settings.

**Requirements:** the Decky LSFG-VK plugin installed and set up on the Deck (its `~/lsfg` script must
exist), Lossless Scaling installed from Steam (the plugin finds its `Lossless.dll`), and Game Mode.
This was built against Decky LSFG-VK 0.12.2 (lsfg-vk 1.x config). Newer plugins write a different config
format; the wrapper then uses it unchanged and says so in `last-run.log`.

**Launch option:** in Steam, on the Vita Link shortcut's Properties, set the launch options to exactly
this (your own install folder), nothing else:

    /home/deck/VitaLink/run-lsfg.sh %command%

lsfg-vk only sees Vulkan, and Vita Link draws with OpenGL, so `run-lsfg.sh` runs the OpenGL through
Zink (OpenGL on Vulkan). Do not paste `MESA_LOADER_DRIVER_OVERRIDE=...` or `~/lsfg` into the launch
options yourself: Steam rewrites non-Steam launch options (it dropped the spaces and the `/`), and the
app then does not start. The wrapper does all of it.

**What it does for smooth, correct pacing:**
- The plugin's profile asks for the *mailbox* present mode, which has no vsync. Vita Link then ran
  150+ loop passes a second (the Deck reported 300+ fps) and frame generation worked on repeated
  pictures: laggy, and the GPU was saturated. `run-lsfg.sh` gives lsfg-vk a **private copy** of the
  plugin's config (`.lsfg-vk.private.toml` next to the app) with present mode `fifo` (vsync) and points
  `LSFG_CONFIG` at it. The plugin's config in `~/.config/lsfg-vk` is only read, never changed.
- Vita Link draws and presents only when a **new Vita frame** arrives or something on screen changed
  (overlay, text, a message). Repeated frames are not presented again.
- Controls are read on their own tick, about 250 times a second, whether or not a picture is presented.
  Toggling the overlay (Select+Y) only flips a flag: no texture, renderer or window is recreated.

**30 FPS mode:** while frame generation is on, `run-lsfg.sh` asks the Vita for 30 FPS for that
launch only (`LSFG_FPS=30`, your remembered Select+B mode is untouched). 30 real frames with the
plugin's 2x multiplier is 60 on the screen: 30 real plus 30 generated frames a second. It is a whole
multiplier: 49 to 60 with only about 10 generated frames a second needs an *adaptive* mode, which
Decky LSFG-VK 0.12.2 and lsfg-vk 1.x do not have.

**The alternative, no frame generation:** SMOOTH mode (864x488, Select+B) delivered 60.1 FPS in one
measurement, and nothing is added to the picture. If the Vita game itself draws 60 frames a second,
that is the best answer: lower latency, no generated frames.

**The latency trade-off (not measured, an estimate):** 2x frame generation holds back about one source
frame (33 ms at 30 FPS) plus a vsync interval, so expect roughly 30-50 ms more between the Vita and the
Deck's screen than the normal start, on top of the USB video delay. It makes 30 FPS look smoother; it
does not make the game feel faster. Controls are not delayed (they are sent on their own tick), but you
see their result later.

**Settings** (all optional, in `vitalink.conf` or the environment; see `deck/vitalink.conf.example`):
`LSFG_FPS`, `LSFG_FIFO`, `LSFG_MULTIPLIER`, `LSFG_PACED`, `LSFG_ZINK`, `LSFG_KOPPER_DRI2`,
`LSFG_DEBUG`, `LSFG_LAUNCHER`.

**Check it works:** open `last-run.log` after a run. You want `GL=zink Vulkan ...`,
`frame generation lsfg config: private copy ... present mode fifo`, `lsfg-vk: Loaded configuration ...`
and **no** `! Present Mode:` line (lsfg-vk only prints that line for a non-vsync mode; the plugin's mailbox
profile printed `! Present Mode: 1`). If the screen freezes or the picture is wrong, quit and start once with
`LSFG_DEBUG=1` in `vitalink.conf`; `last-run.log` then gets an `lsfg:` line every second (control ticks,
presents by cause, longest gaps) plus Vulkan and Mesa messages. Send that log with the problem.

**Rollback:** clear the shortcut's launch options (back to a normal start; nothing else to undo).
Delete `.lsfg-vk.private.toml` if you like; nothing reads it unless `run-lsfg.sh` writes it again.
To go back to the previous Vita Link folder, see [How do I uninstall?](#how-do-i-uninstall).

## Building

### Plugin

The plugin is built with [VitaSDK](https://vitasdk.org) and plain `make` (no CMake):

```sh
# Install VitaSDK (see vitasdk.org), then:
export VITASDK=/usr/local/vitasdk
export PATH=$VITASDK/bin:$PATH

git clone --recursive https://github.com/MrBlue1o7/VitaLink.git
cd VitaLink/vita-plugin
make vitastream.skprx VIDEO_KERNEL_POOL=1    # output: vitastream.skprx (rename to vitastream_vitalink.skprx)
./build_vitalink.sh ../out                   # or: all variants, named, with SHA256SUMS
make -C tests test-vitalink                  # host unit tests for the input path
```

Release builds are reproducible: building tag `v2.3-vl2` with `build_vitalink.sh`
produces the same `vitastream_vitalink.skprx` as the release
(SHA-256 `372507bc…`). This was checked for v2.3-vl2 only, not yet for v2.3-vl3.

### Deck app

Vita Link is plain Python 3 and needs no compiling. It uses:

- **PySDL2 0.9.17** with the **SDL2 2.32.10** runtime (`pysdl2-dll` wheel) for the window, rendering and gamepad;
- **pyusb 1.3.1** (vendored in `deck/vendor/`) on the system **libusb-1.0** for USB controls;
- **V4L2** through `ctypes` for video, so no OpenCV, GStreamer or OBS;
- **PipeWire** through `pactl` for audio routing.

To run from the source tree on Linux, install PySDL2 and pysdl2-dll (or set
`VITALINK_SYSTEM_SDL=1` to use the system SDL2) and run `python3 deck/vitalink_app.py`.
To build the release archive, which bundles PySDL2 and SDL2 into `vendor/`:

```sh
deck/package.sh            # writes dist/vitalink-<version>-x86_64.tar.gz
```

Four of the tests CI runs on pushes to `main` and on pull requests (the full list is in `.github/workflows/ci.yml`). Run them from `deck/`; the protocol test needs the submodule:

```sh
python3 tests/test_controls_v04.py
python3 tests/test_mapping_v05.py
python3 tests/test_doctor.py
python3 tests/test_protocol_vectors.py
```

## Known issues

This is an early release. Please report what you see (the bug template asks for the doctor output and
`last-run.log`).

- **LBP (LittleBigPlanet) down-stick issue, parked.** Pushing the left stick all the way down has changed
  layers wrongly in LBP. A fix for the Deck's stick Y wrap is in, and `STICK_RANGE_CAP=2-253` is an opt-in
  workaround, but the LBP behaviour is not closed.
- **Audio keeps playing after closing Vita Link from Steam (Game Mode).** A cleanup helper unloads it
  within about 10 s; that fix has not been confirmed on a clean release install.
- **Crunchy audio right after plugging the Vita in.** Vita Link reloads the audio loopback once after the
  first 3 seconds (`AUDIO_SETTLE_S`); not yet confirmed on a clean release install. Restarting Vita Link
  clears it.
- **Audio sometimes fails to start after quick replugs.** The Deck then plays static or nothing while the
  Vita keeps using its own speakers. A later plugin build (v2.3-vl3, not released yet) starts audio in its own thread with retries, which
  should fix it; unconfirmed. Workaround: plug the Vita in, wait about 5 seconds, then open Vita Link.
- **Select+Y (overlay) can freeze the picture when frame generation is on.** Seen once with `run-lsfg.sh`;
  not reproduced or explained. Start with `LSFG_DEBUG=1` and send `last-run.log` if it happens.
- **Controls thread crash on replug.** 0.4.4 serializes every libusb call, which fixed the common crash, but
  a crash was still seen once afterwards. Under investigation.
- **FULL mode is not a steady 60 FPS** (see Performance). Use SMOOTH or 896x504 for 60 FPS games and 30 FPS for 30 FPS games.
- **Mirror mode is not included** in this release (see below).

## Not in this release: Mirror mode

Mirror (the Deck's screen on the Vita, with the Vita's buttons driving the Deck) is **experimental and
hidden**. The code is still in the repository but off unless you set `EXPERIMENTAL_MIRROR=1` in
`vitalink.conf`; with it off, Select + R1 only shows "Mirror isn't in this release". Mirror needs a separate
plugin build (`VITALINK_MIRROR=1`, `bcdDevice 0x0102`) that is not published, and it has **not been
validated on a real Vita**: the plugin would write into the display framebuffer. Do not use it on a Vita
you cannot recover with VitaShell. The flag only gates the in-app hotkey: the standalone script
`vitalink_mirror.py` is in the archive and bypasses it, so running it directly starts the same
unvalidated path. Notes for developers are in [docs/mirror-setup.md](docs/mirror-setup.md)
and [docs/mirror.md](docs/mirror.md).

## Troubleshooting: the doctor

`python3 ~/VitaLink/vitalink_app.py --doctor` checks the things that make a setup fail and prints one
line per check with a repair step: PySDL2/SDL, libusb, pyusb, whether the Vita enumerates, whether the
input interface exists, the advertised plugin version, the video node and camera, the audio source, and
which controls transport is live. `--doctor-report report.txt` writes it to a file; IP addresses and
home folders are already removed. In the app, the same report is Select + D-pad Right (F7).

What each check means, and what it deliberately cannot prove (USB input is one-way), is in
[docs/diagnostics.md](docs/diagnostics.md).

## Safety and uninstall

Vita Link does not install custom firmware and does not permanently change the Vita.
It needs HENkaku/Ensō and taiHEN already. What you add is a taiHEN plugin you can
remove, and an app that lives in `~/VitaLink` on the Deck.

### Is a kernel plugin safe?

The Vita side is a taiHEN kernel plugin (`.skprx`), the same kind as upstream
vitastream and common tools such as PSVshell. Kernel access is needed for the
work it does:

- capturing the screen through the Vita's hardware color converter (IFTU)
- presenting the Vita as a USB video, audio and input device (SceUdcd)
- injecting controller input through vitacompanion's kernel API
- switching the panel backlight (SceOled / SceLcd)

A bug in any kernel plugin can crash the Vita or, in the worst case, stop it
booting until plugins are skipped. That is the usual risk of taiHEN plugins,
not something unique to this one.

From reading this fork's source, the plugin does not flash firmware or touch
the bootloader, does not write to system partitions such as `os0:` or `vs0:`,
and does not use the network (there are no socket or `sceNet` calls; USB is
local). The only file the release plugin creates is `ur0:tai/vitastream.cfg`,
and only if that file is not already there (two default lines, `screen=on` and
`speakers=on`). Diagnostic builds also write a log at
`ux0:data/vitastream_diag.txt`; the release `.skprx` is not a diagnostic build.

The default plugin build does not write the display framebuffer (only the separate, unpublished
experimental Mirror build does, see [Not in this release](#not-in-this-release-mirror-mode)); it reads the
screen for capture and switches the backlight.

The plugin is GPL-3.0, the source is public, and release builds are reproducible with the same VitaSDK:
`./build_vitalink.sh` on a release tag produces the published `vitastream_vitalink.skprx`, whose SHA-256 is
listed on the release page (checked for `v2.3-vl2` only, which gives `372507bc…`).

If the Vita fails to boot after you install it, hold **L** while powering on
to skip plugins, then open VitaShell, comment out or delete the
`ur0:tai/vitastream_vitalink.skprx` line in `ur0:tai/config.txt`, and reboot.

### How do I uninstall?

**On the Vita:** hold **L** at boot if you need to skip plugins, then in
VitaShell comment out or remove the `ur0:tai/vitastream_vitalink.skprx` line
in `ur0:tai/config.txt`. You can also delete that `.skprx` and, if you want,
`ur0:tai/vitastream.cfg`. Reboot.

**On the Deck:** quit Vita Link, delete `~/VitaLink`, delete
`~/.local/share/applications/vitalink.desktop`, and remove the non-Steam
shortcut from your Steam library. If you installed the udev rule described in
[deck/INSTALL-DECK.md](deck/INSTALL-DECK.md), remove it with:

```sh
sudo rm /etc/udev/rules.d/70-vitalink-vitastream.rules
sudo udevadm control --reload-rules
```

Type the `sudo` password yourself when prompted.

## Version history

See [CHANGELOG.md](CHANGELOG.md). Each released version is tagged (`v0.1` onwards)
with its Deck archive attached to the release. The list of published releases is on the
[releases page](https://github.com/MrBlue1o7/VitaLink/releases).

## Credits

- [devnoname120](https://github.com/devnoname120) for [vitastream](https://github.com/devnoname120/vitastream)
  and [vitacompanion](https://github.com/devnoname120/vitacompanion)
- [Xerpi](https://github.com/xerpi) for [vita-udcd-uvc](https://github.com/xerpi/vita-udcd-uvc), the original
  USB video plugin
- [PyUSB](https://github.com/pyusb/pyusb), [PySDL2](https://github.com/py-sdl/py-sdl2) and [SDL](https://www.libsdl.org)
- [lsfg-vk](https://github.com/PancakeTAS/lsfg-vk), Decky LSFG-VK and Lossless Scaling, used only by the optional frame generation launcher
- The HENkaku, taiHEN and VitaSDK teams

## License

- Vita Link (`deck/`, docs): [MIT](LICENSE)
- vitastream-vitalink (`vita-plugin/`): GPL-3.0, like upstream vitastream
- Third-party notices, including which license files ship in the git tree versus
  the Deck release tarball, are in [NOTICE](NOTICE). In short: the source tree's
  `deck/vendor/` contains pyusb (BSD-3-Clause). The release archive also bundles
  PySDL2 and SDL2, with their licenses under `vendor/` inside the tarball.
