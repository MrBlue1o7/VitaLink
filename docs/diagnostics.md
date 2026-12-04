# Diagnostics: "why isn't it working?"

Vita Link can fail in six different places, and they look alike from the couch:
no device, the wrong plugin, a permission or busy problem, no video, no audio, or
no usable input backend. The doctor turns that into one screen with a repair step
per line instead of a terminal session.

## Two ways to run it

- **In the app:** Select + D-pad Right (F7 on a keyboard). The short report
  appears over the picture; press the same combination again to close it. It
  reads the live state of the running app, including the controls transport and
  the USB write timings.
- **From a terminal:** `python3 ~/VitaLink/vitalink_app.py --doctor`. This checks
  a fresh process, which is what you want when the app will not start at all.
  `--doctor-report report.txt` also writes the report to a file. The exit status
  is non-zero when something is broken, so it can be used in a script.

## What each check means

| Check | What it proves | If it fails |
|---|---|---|
| python | interpreter is 3.8 or newer | install python3 |
| sdl | PySDL2 imports and the SDL runtime answers | reinstall with `install-deck.sh`, or set `VITALINK_SYSTEM_SDL=1` |
| libusb | a usable libusb-1.0 was found | install libusb, or set `VITALINK_LIBUSB` |
| pyusb | the bundled pyusb imports | use the release archive/installer; the vendored copy is missing |
| usb device | a `054c:1337` device enumerates | cable is data, Vita is on, plugin is loaded, try another port or a powered hub |
| usb permission | the configuration descriptors can be read | install the uaccess rule from `deck/`, then replug |
| input interface | interface 4 (class `0xFF`/`'V'`/`'L'`) exists | the stock vitastream plugin is loaded: install vitastream-vitalink |
| plugin version | the advertised `bcdDevice` | `0x0100` cannot switch the Vita panel; update to v2.3-vl2+ |
| video device | a Vita V4L2 node exists (name contains `PSVita`/`vitastream`) | the Vita is not streaming, or the plugin is not loaded |
| video capture | the node can be opened, or is already streaming at N fps | permission, busy camera, or a replug |
| audio output | `pactl` reaches the sound server and a default sink exists | start PipeWire's pulse layer, pick an output |
| vita audio source | the Vita's USB audio is visible to PipeWire | plug in, wait, check the plugin's `speakers=` setting |
| controls | which transport is live and why the other is not | the reason string maps to one repair, listed in the report |
| usb timing | median/max packet write and rate | above 10 ms suggests a busy hub or another heavy USB device |
| mapping | the active profile and any `vitalink.conf` problems | fix the setting, or `MAPPING=off` to fall back |

## What the report already removes

IPv4 addresses, `/home/<user>` and `/Users/<user>` paths, and `user=`-style
fields. Device paths (`/dev/video0`, bus and address numbers) and version strings
stay, because they are what makes a report diagnosable. Nothing about a game,
a save or an account is collected.

## What it deliberately cannot tell you

USB is one-way for input in this protocol. The host can prove that the device
enumerates, that the input interface exists, that a packet was written and how
long the write took. It **cannot** prove that the Vita applied it: that
vitacompanion resolved ABI 3, that a button reached `SceCtrl`, or that the Vita
panel honoured a backlight request. `bcdDevice` is an advertisement, not a
behavioural proof.

Consequently:

- "controls: USB OK" means "we are sending, and the plugin's rules say the Vita
  releases everything after 250 ms of silence". It is not a claim that a game
  responded.
- If a button does nothing while the doctor says USB is fine, the useful next
  steps are the plugin's diagnostic build (which traces packet buttons and what
  the `SceCtrl` kernel view sees) and a bug report with both logs.

A readback path (capabilities and counters over EP0) would close this gap. It is
designed but not implemented; see `docs/roadmap.md` and the plugin repository's
`docs/vitalink-wiring-analysis.md`.
