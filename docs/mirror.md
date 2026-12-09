# Mirror mode: your Deck's screen on the Vita

> **Experimental, not in the v0.5.0 release.** Mirror is hidden by default (`EXPERIMENTAL_MIRROR=1` enables it) and has not been validated on real hardware. See [mirror-setup.md](mirror-setup.md).

Vita Link normally sends the Vita's screen to the Deck. **Mirror mode turns it
around:** the Deck's screen goes to the Vita's panel, and the Vita's buttons and
sticks come back so the game on the Deck is playable handheld. One cable, no
network, no second app on the Vita.

```sh
python3 ~/VitaLink/vitalink_mirror.py          # 480x272 at 30 fps
python3 ~/VitaLink/vitalink_mirror.py --source test   # no compositor needed
```

## What you need

| Piece | Needs |
|---|---|
| Vita plugin | `vitastream-vitalink` built with `VITALINK_MIRROR=1` (`bcdDevice 0x0102`) |
| Deck | USB cable the Vita is plugged in with, `libusb-1.0`, `/dev/uinput` writable for the virtual pad |
| Capture | `ffmpeg`, and either DRM (`kmsgrab`, needs permission for `/dev/dri/card0`) or an X11 display. Without either, the app runs on its built-in test pattern so you can check the link before fighting the compositor. |
| Audio | not in v1: the Vita's speakers stay quiet. See "What is not here yet". |

Nothing else runs on the Deck: this app owns the Vita's vendor interface while
it streams, so close Vita Link first.

## How it works

```
Deck game ──▶ ffmpeg (scale + RGB565) ──▶ USB bulk OUT, interface 4 alt 1 ──▶ Vita panel
                    ▲                                                        │
                    └──── virtual gamepad ◀── EP0 vendor read ◀── SceCtrl ───┘
```

- The plugin's vendor interface becomes **alternate setting 1**: the same OUT
  endpoint as the control packets, but bulk and 512 bytes. No new endpoint, no
  second device.
- Frames are 480x272 RGB565 (261 KB, ~7.8 MB/s at 30 fps) in records of 20-byte
  headers plus payload, split into 8 chunks. The Vita assembles a frame from any
  chunk order, then converts it into the panel buffer it is already showing.
- The Vita's controller state comes back on EP0 (`bRequest 0x42`, 16 bytes), and
  this app turns it into a uinput gamepad, so the game sees an ordinary pad.
- Latency is measurable end to end: the Vita reports the last frame it displayed,
  and the app subtracts its own frame counter.

The wire format is in `include/vl_mirror_proto.h` in the plugin repository; the
Vita-side logic that is testable on a workstation is in `src/vl_mirror_core.c`.

## The window

**Setup**: what is connected, why not, and what to do about it.

| Row | Green | Amber | Red |
|---|---|---|---|
| VITA | enumerated | — | cable, permissions, or the Vita is off |
| PLUGIN | `0x0102`, mirror offered | — | old plugin without mirror support |
| CAPTURE | screen source chosen | fell back to the test pattern | capture failed |
| CONTROLS | uinput pad created | — | `/dev/uinput` not writable |

**Live**: the outgoing picture, a `LIVE` badge, and a stats card with frames per
second, megabits per second, glass-to-glass latency and dropped frames. The strip
along the bottom repeats the four rows so a problem is visible without leaving
the stream.

Keys: `F2` preview on/off, `Esc` quit. In `--headless` mode nothing is drawn and
one line per second goes to stdout, which is what a Steam shortcut should use.

## Controls

The Vita reports SceCtrl exactly as the hardware sees it, so the game gets:

| Vita | Virtual pad |
|---|---|
| Cross / Circle / Square / Triangle | A / B / X / Y |
| L / R | LB / RB |
| L2 / R2 (PS TV style 0x100/0x200 bits) | analog triggers, full press |
| D-pad | hat |
| Left / right stick | left / right stick |
| Start / Select / PS | Start / Select / Guide |
| L3 / R3 | stick clicks |

Sticks are scaled from the Vita's 0..255 to evdev's -32768..32767, so centring
and full tilt land where a native pad puts them.

## Options

| Flag | Default | Meaning |
|---|---|---|
| `--size WxH` | `480x272` | frame size; 960x544 is possible but needs ~31 MB/s at 30 fps |
| `--fps N` | `30` | target frame rate |
| `--chunks N` | `8` | records per frame; more chunks = finer retry, same bytes |
| `--source auto\|kmsgrab\|x11grab\|test` | `auto` | try DRM, then X11, then the test pattern |
| `--display :0` | `$DISPLAY` | X11 display for `x11grab` |
| `--input-ms N` | `20` | how often the Vita's controls are read |
| `--no-pad` | off | do not create the virtual gamepad |
| `--preview on\|off` | `on` | window with the preview |
| `--headless` | off | no window at all |
| `--dry-run` | off | full pipeline, no USB (prints what it would send) |
| `--duration N` | 0 | stop after N seconds |

`MIRROR_FFMPEG=/path/to/ffmpeg` overrides the binary if SteamOS did not ship one
where the app can find it.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| "plugin advertises 0x0101" | the Vita runs a build without mirror support: rebuild with `make VITALINK_MIRROR=1` |
| "no permission for the Vita's USB device" | install `deck/70-vitalink-vitastream.rules`, replug |
| "the vendor interface is busy" | quit Vita Link (it owns the same interface) |
| black or frozen Vita panel | capture failed: try `--source test` first, then `--source x11grab --display :0` |
| picture appears but colours are wrong | the Vita's panel buffer was not the expected 32-bit format; the plugin refuses to guess and logs it |
| game ignores the Vita | `/dev/uinput` missing: add the udev rule below, or run with `--no-pad` and use Steam Input instead |

udev rule for the virtual pad (`/etc/udev/rules.d/71-uinput.rules`):

```udev
KERNEL=="uinput", SUBSYSTEM=="misc", MODE="0660", TAG+="uaccess"
```

## What is not here yet

- **Audio.** The Deck's sound does not reach the Vita: that needs an isochronous
  OUT endpoint and a mixer tap on the Vita, which is a separate project from this
  frame path.
- **960x544 at 60 fps.** The bus can carry it (31 MB/s) but the Vita's CPU does
  the colour conversion, so the safe default is 480x272 and the app lets you try
  bigger sizes deliberately.
- **Compression.** RGB565 keeps the Vita side simple enough to trust; a JPEG or
  delta path is future work, and the protocol has a type byte for it.
- **Hardware validation of the plugin side.** Host-side test coverage exists,
  but no hardware run has been completed here. The USB endpoint switch, display
  write and EP0 reply need a real Vita. See `docs/mirror.md` in the plugin
  repository for the exact checks and failure symptoms.
