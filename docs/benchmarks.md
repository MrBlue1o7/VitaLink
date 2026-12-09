# Benchmarks and measurements

This page separates three very different kinds of number, and keeps them apart on
purpose:

| Label | Meaning |
|---|---|
| **calculated** | arithmetic from the frame format (NV12, 1.5 bytes per pixel). True by construction, not evidence about any machine. |
| **measured, one setup** | a reading from the maintainer's hardware, described in full below. Not a promise for other decks, Vitas, hubs or cables. |
| **reproduced** | the same measurement repeated on a second, independently described setup. Nothing on this page is at this level yet. |

The goal is that a reader can tell what a number proves. Today: the data rates
are calculated, two Deck readings are measured on one setup (one overlay reading from
Vita Link 0.1 and one per-mode run from 2026-12-04, raw output not included), and latency
and battery are open. Nothing here should be quoted as "measured performance" without its label.

## The reference rig

Recorded so a measurement can be attributed to one machine:

| Item | Value |
|---|---|
| Host | Steam Deck LCD, SteamOS 3.9.5 |
| Vita | PS Vita Slim (PCH-2000), firmware 3.60, Ensō + taiHEN |
| Input injection | vitacompanion 1.11 (kernel ABI 3) |
| Plugin | vitastream-vitalink v2.3-vl2 (`bcdDevice 0x0101`); the current plugin release, v2.3-vl3, has not been measured here |
| Link | USB-C hub, micro-USB cable to the Vita |
| App | Vita Link (see each row for the version) |

For any new row, also record: app version and commit, plugin SHA-256, the exact
USB topology (direct port or hub model), the selected video mode, and whether the
Vita's own panel was on (`VITA_SCREEN=on` makes latency measurements possible).

## Video data rates (calculated)

The Vita's USB link is described as carrying roughly **41-45 MB/s** (see the upstream
measurement below, taken on a Mac host; not yet measured on the Deck). NV12 is
1.5 bytes per pixel, so:

| Mode | Resolution | Frame rate | Video data rate | Fits the measured ceiling? |
|---|---|---|---|---|
| FULL | 960x544 | 60 | 47.0 MB/s | no |
| 896x504 | 896x504 | 60 | 40.6 MB/s | yes |
| SMOOTH | 864x488 | 60 | 37.9 MB/s | yes, with headroom |
| 30 FPS | 960x544 | 30 | 23.5 MB/s | yes |

The ceiling itself is a **measured, one setup** number from upstream vitastream:
about 45.0 MB/s sustained, on a Mac host, where 960x544 capture reached 52-57 FPS
depending on the port (front port 52.15 FPS, rear port 57.45 FPS with the same
binary). See the plugin repository's `docs/usb-ceiling-2026-09-19.md`. That is
not a Deck measurement and not a universal port rule.

## Delivered frames per second

| Mode | Result | Evidence | Notes |
|---|---|---|---|
| FULL, 960x544@60 | 49.2 FPS (frame gap 20.3 ms) | **measured, one setup** | one run, raw output not included: Steam Deck, 2026-12-04, 8 s per mode, one game on screen |
| FULL, 960x544@60 | 51 FPS | **measured, one setup** | one overlay reading in Vita Link 0.1; a single screenshot, not a timed run |
| SMOOTH, 864x488@60 | 60.1 FPS (frame gap 16.7 ms) | **measured, one setup** | same run as above, raw output not included; 60 is also what the data rates above predict |
| 896x504@60 | not yet measured | — | offered by upstream vitastream, not in the Select+B cycle |
| 30 FPS, 960x544@30 | 30.0 FPS (frame gap 33.4 ms) | **measured, one setup** | same run as above, raw output not included; half the USB load |

In the 2026-12-04 run the *distinct* (changed) frames were only 25-30 a second in every mode:
the game on the Vita was drawing about 30 new pictures a second, so most of the 49 or 60
delivered frames were repeats. What counts is the game's own frame rate.

To produce these numbers, close Vita Link and run:

```sh
python3 ~/VitaLink/vitalink_videobench.py --seconds 10
```

It prints, per mode: frames/s, distinct frames/s, frame-gap average/p95/max, how
many gaps were later than 1.5 frames, and the MB/s actually delivered.

## Control and video latency

| Measurement | Result | Evidence |
|---|---|---|
| Wi-Fi controls, command round trip | median about 7 ms, spikes of 150-460 ms | measured during development on home Wi-Fi, raw data not included; shown as ACK in the overlay |
| USB controls, Deck to Vita | not yet measured | needs a 240 FPS camera and `VITA_SCREEN=on` |
| Video, Vita panel to Deck screen | not yet measured | film a running timer on the Vita next to its picture on the Deck |
| USB input write time | available live in the overlay | "WRITE x/y MS (MED/MAX 5S)"; a host-side figure, not end-to-end latency |

The doctor reports the same write timings outside a game:

```sh
python3 ~/VitaLink/vitalink_usbinput.py bench --count 500
```

## Battery

Not yet measured. The recipe: on battery, log
`cat /sys/class/power_supply/BAT1/power_now` every 10 s for 30 minutes with Vita
Link streaming, then again idle with the same brightness and the same game paused,
and report both means with the deck's charge level.

## Contributing a measurement

A number is only useful with its rig. Copy this block into an issue or pull
request, fill it in, and label each value calculated/measured/reproduced:

```text
Vita Link version:        (shown on the overlay and in the first line of last-run.log, or the release tag)
Plugin:                   (release tag and SHA-256)
Vita model/firmware:      (1000 / Slim / TV, firmware, Ensō?)
Host model/OS:            (Steam Deck LCD/OLED, SteamOS version, or distro)
USB topology:             (direct port, hub model, cable)
Video mode:               (FULL / SMOOTH / 30 FPS / custom)
Vita panel during test:   (VITA_SCREEN=on or auto)
videobench output:        (paste the four lines)
Doctor report:            (app --doctor, redacted)
Battery:                  (method, mean mW, deck charge %, brightness)
```

`vitalink_app.py --doctor` prints the machine-side half of this automatically:
PySDL2/SDL version, libusb and pyusb, whether the Vita enumerates, whether the
input interface and the video node are present, the advertised plugin version,
the audio source and the controls transport. It redacts IP addresses and home
folders, so the report can be pasted in public.
