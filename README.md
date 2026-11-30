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

*Vita Link 0.1 with the status overlay open (IP address redacted).*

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
- Firmware 3.60-3.74 with HENkaku/Ensō and taiHEN
- [vitastream-vitalink](https://github.com/MrBlue1o7/vitastream-vitalink/releases) plugin, loaded instead
  of stock vitastream (stock vitastream works for video and audio, with Wi-Fi controls only)
- [vitacompanion](https://github.com/devnoname120/vitacompanion) 1.11, required for all controls
  (USB and Wi-Fi)

**Steam Deck**
- SteamOS 3 with its stock Python 3 (3.8 or newer), libusb-1.0 and PipeWire
- A USB-C hub or adapter and a cable for the Vita (micro-USB on the Vita Slim)
- The Vita on the same Wi-Fi network, only if you want the Wi-Fi control fallback

## Compatibility

| Component | Tested | Not yet tested |
|---|---|---|
| Vita model | PS Vita Slim (PCH-2000) | PS Vita 1000 (OLED), PS TV |
| Firmware | 3.60, Ensō, taiHEN | 3.61-3.74 |
| Input injection | vitacompanion 1.11 | other vitacompanion versions (the plugin refuses unknown ABIs) |
| Host | Steam Deck, SteamOS 3.9.5 | Steam Deck OLED, other SteamOS versions, desktop Linux |
| Connection | USB-C hub + micro-USB cable | direct USB-C to micro-USB cable, other hubs |

## Installation

### 1. Vita

1. Install vitacompanion 1.11 if you have not already.
2. Download `vitastream_vitalink.skprx` from the
   [plugin releases](https://github.com/MrBlue1o7/vitastream-vitalink/releases) and copy it to `ur0:tai/`.
3. In `ur0:tai/config.txt`, under `*KERNEL`, add `ur0:tai/vitastream_vitalink.skprx` and remove or
   comment out any `vitastream.skprx` or `udcd_uvc.skprx` line. Load only one of them.
4. Reboot the Vita.

If the Vita ever fails to boot after a plugin change, hold **L** while powering on to skip plugins, then fix
`config.txt` with VitaShell.

### 2. Steam Deck

1. Download `vitalink-<version>-x86_64.tar.gz` from the [releases](https://github.com/MrBlue1o7/VitaLink/releases).
2. In Desktop Mode, open Konsole where you saved it and run:
   ```sh
   tar xzf vitalink-0.4.4-x86_64.tar.gz
   ./VitaLink-0.4.4/install-deck.sh
   ```
   Everything goes into `~/VitaLink`. Nothing system-wide is changed, so SteamOS updates do not remove it.
3. In Steam, choose **Games > Add a Non-Steam Game to My Library**, tick **Vita Link** and add it.
4. Launch it from Steam and pick the **Gamepad with Mouse Trackpad** controller template.

Full details: [deck/INSTALL-DECK.md](deck/INSTALL-DECK.md).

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
| Hold Select + Start (1.5 s) | Quit |

## Configuration

Settings live in `~/VitaLink/vitalink.conf`. The installer keeps your file on
updates and adds new settings with defaults.

| Setting | Values | Default | Notes |
|---|---|---|---|
| `VITA_IP` | IP address | example value | Vita's Wi-Fi address, for Wi-Fi controls only |
| `CONTROLS` | `auto`, `usb`, `wifi` | `auto` | `auto` uses USB when the plugin is present |
| `PROFILE` | `default`, `shooter`, `classic` | `default` | `shooter` puts Vita L/R on the triggers |
| `MAP_<button>` | Vita target(s) | none | e.g. `MAP_RT=r1`, `MAP_R3="front:1700,900"`, `MAP_RB="r1+rear-ur"` |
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
| SMOOTH | 864x488 | 60 FPS | 37.9 MB/s |
| 30 FPS | 960x544 | 30 FPS | 23.5 MB/s |

Upstream vitastream measured a sustained video ceiling of about **45.0 MB/s**
over the Vita's USB link ([measurement notes](https://github.com/devnoname120/vitastream/blob/main/docs/usb-ceiling-2026-09-19.md),
on a Mac host, where 960x544 capture reached 52-57 FPS depending on the port).
FULL needs slightly more than that, so it cannot hold a steady 60 FPS; SMOOTH
and 30 FPS fit within it. On the Deck, one overlay reading in FULL mode showed
51 FPS (the screenshot above, Vita Link 0.1). Delivered frame rates on the Deck
have **not yet been benchmarked** per mode; to do it, close Vita Link and run
`python3 ~/VitaLink/vitalink_videobench.py`, which prints frames per second,
distinct frames per second and frame-gap statistics for each mode.

### Latency and battery

| Measurement | Result | How to measure |
|---|---|---|
| Wi-Fi controls, command round trip | median about 7 ms, spikes of 150-460 ms | vitacompanion acknowledgement time, shown as ACK in the overlay (measured during development on home Wi-Fi) |
| USB controls, Deck to Vita | not yet measured | with `VITA_SCREEN=on`, film the Deck's buttons and the Vita's own screen together with a 240 FPS camera and count frames from press to reaction; repeat with `CONTROLS=wifi` to compare |
| Video, Vita to Deck screen | not yet measured | film a running timer on the Vita screen next to its picture on the Deck (with `VITA_SCREEN=on`) and compare |
| Deck battery drain | not yet measured | on battery, log `cat /sys/class/power_supply/BAT1/power_now` (µW) every 10 s for 30 minutes with Vita Link running, and again idle, then compare |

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
(SHA-256 `372507bc…`).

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

## Known issues

- **Audio sometimes fails to start after quick replugs.** The Deck then plays static or nothing while the
  Vita keeps using its own speakers. Starting the plugin's audio from the USB callback can fail after rapid
  reconnects. Workaround: plug the Vita in, wait about 5 seconds, then open Vita Link; if it happens, reopen
  Vita Link.
- **Controls thread crash on replug.** 0.4.4 serializes every libusb call, which fixed the common crash, but
  a crash was still seen once afterwards. Under investigation.
- **FULL mode is not a steady 60 FPS** (see Performance). Use SMOOTH for 60 FPS games and 30 FPS for 30 FPS games.

## Version history

See [CHANGELOG.md](CHANGELOG.md). Each version is tagged (`v0.1` to `v0.4.4`)
with its Deck archive attached to the release.

## Credits

- [devnoname120](https://github.com/devnoname120) for [vitastream](https://github.com/devnoname120/vitastream)
  and [vitacompanion](https://github.com/devnoname120/vitacompanion)
- [Xerpi](https://github.com/xerpi) for [vita-udcd-uvc](https://github.com/xerpi/vita-udcd-uvc), the original
  USB video plugin
- [PyUSB](https://github.com/pyusb/pyusb), [PySDL2](https://github.com/py-sdl/py-sdl2) and [SDL](https://www.libsdl.org)
- The HENkaku, taiHEN and VitaSDK teams

## License

- Vita Link (`deck/`, docs): [MIT](LICENSE)
- vitastream-vitalink (`vita-plugin/`): GPL-3.0, like upstream vitastream
- Bundled pyusb: BSD-3-Clause; PySDL2: public domain / zlib; SDL2: zlib. Their license files ship in `deck/vendor/`.
