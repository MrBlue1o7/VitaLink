# Changelog

## Vita Link (Steam Deck app)

### 0.6.0-dev

Linux desktop foundation. On SteamOS, Vita Link is meant to behave as in 0.5.0. This is not a release.

**New**
- A platform check (`deck/vitalink_platform.py`) uses the same `ID=steamos` test as `run-vitalink.sh`.
  Mirror mode and `run-lsfg.sh` are unchanged on a Steam Deck. On any other computer they are skipped,
  with one log line and a doctor note. Video, audio and controls still run.
- `install-deck.sh` also installs on a generic x86_64 Linux PC (Linux Mint first). It still never runs
  sudo. A missing program is explained, with the command to fix it, and the copy finishes. Commands that
  need root (the udev rule, the `video` group) are written out in `deck/INSTALL-LINUX.md` for you to run.
- The doctor explains camera permission (the `video` group and the uaccess udev rule), how to get SDL,
  and how the Vita audio source is chosen on PipeWire or PulseAudio.

**Tests**
- Current Deck behavior is pinned before those changes: View/Select hotkeys, opening only the first
  gamepad, the Deck's two trackpads, the existing frame-generation launcher tests, and the installer
  keeping your settings.

**Fixes**
- Pressing B in Steam Deck Desktop Mode could close Vita Link. Steam's desktop layout turns B into
  the Escape key, and Escape quit the app whenever no gamepad was open. Escape no longer quits.
  Close the window, or hold Select + Start for 1.5 seconds. Not re-checked on a Deck yet.

**Not checked on hardware with this change**
- A real Linux Mint PC, the Vita's PipeWire or PulseAudio source name there, and whether that PC needs
  the `video` group or the udev rule.
- A Steam Deck retest. The new tests lock the Deck path; please still run through a session.

### 0.5.0 (2026-12-09)

Use the released **vitastream-vitalink v2.3-vl2** plugin. A later plugin build, v2.3-vl3, adds an
audio-start fix (see audio fixes below) but is not released yet.
Tested on one setup so far: PS Vita Slim (PCH-2000), firmware 3.60, Deck LCD, SteamOS 3.9.5, USB-C hub.

**New**
- **Visual control mapper** (Select + D-pad Up / F5): a picture of the Vita, front and rear; press-to-bind;
  unmapped inputs highlighted; a Deck outline showing the control in use; live input visualizer with the
  stick values sent; undo/redo; saved as JSON profiles in `mappings/` (old `PROFILE`/`MAP_*` still work,
  `MAPPING=off` returns to them). Tapping a control selects and inspects it; a selected stick shows its
  live position, deadzone and full-push rings, raw and sent values.
- **Doctor: "why isn't it working?"** Select + D-pad Right (F7) shows a short report in the app;
  `--doctor` prints the full version and `--doctor-report PATH` writes it to a file. It checks
  PySDL2/SDL, libusb, pyusb, the Vita's USB device and input interface, the advertised plugin version,
  the video node and camera, the audio source and the controls transport, and gives a repair step per
  failing check. IP addresses and home folders are redacted.
- **Optional frame generation (Decky LSFG-VK), off by default.** `run-lsfg.sh` runs Vita Link's OpenGL
  through Zink and starts it through the Decky plugin's `~/lsfg` script. Nothing changes unless you set the
  Steam launch option `/home/deck/VitaLink/run-lsfg.sh %command%` (use your own install folder). It gives
  lsfg-vk a private vsync (`fifo`) copy of the plugin's config (your files are never written) and presents
  only on a new Vita frame. `LSFG_FPS`, `LSFG_FIFO`, `LSFG_MULTIPLIER`, `LSFG_ZINK`, `LSFG_DEBUG` and the
  rest are in `vitalink.conf.example` (all commented out). Built against Decky LSFG-VK 0.12.2. Known
  problem: Select+Y (overlay) has frozen the picture with frame generation; not yet explained.
- `STICK_RANGE_CAP=lo-hi` (off by default), e.g. `2-253`: clamps every stick value sent to the Vita. Shown
  on the overlay's SENT line and in the mapper's stick inspector.
- Rear-touch mode: the Deck touchscreen can drive the Vita's rear touchpad (`TOUCHSCREEN=rear`,
  Select + D-pad Left / F6, or the mapper). Keyboard keys can be bound in the mapper;
  `MOUSE=right-stick` turns mouse/trackpad motion into the Vita right stick.
- Stick feel: optional `ANTI_DEADZONE` and `STICK_OUTER` (defaults keep the 0.4.4 values exactly).
- `TRACE_INPUT=1` (or `--trace-input`) logs every change of what is sent to `vitalink-input-trace.log`.
- Installer: `VITALINK_DEST` installs a side-by-side copy with its own menu entry.

**Audio fixes** (written against the maintainer's reports; **not yet confirmed on a clean release install**)
- Crunchy or distorted audio right after plugging the Vita in: once the Vita's packets have flowed steadily
  for `AUDIO_SETTLE_S` (default 3 s), Vita Link reloads the loopback once per plug-in (a ~50 ms gap), which
  is what restarting Vita Link did by hand. `AUDIO_SETTLE_S=0` turns it off.
- The Vita's audio kept playing on the Deck after closing Vita Link from Steam (Game Mode): the cleanup
  helper now runs as a transient `systemd --user` unit outside Steam's process tree and unloads the loopback
  within about 10 s of any exit, including a kill. SIGTERM/SIGHUP/SIGINT unload the audio first.
- Silent audio after a quick replug (plugin side, vitastream-vitalink v2.3-vl3): audio start now runs in the
  plugin's own thread and retries with a bounded backoff instead of failing once with `0x80027101`.
- The overlay and doctor now say so when the Deck has no real audio output, or when no audio packets arrive,
  instead of showing "AUDIO ON".

**Fixes**
- A stick pushed all the way down could reach the Vita as UP on the Deck's HIDAPI path (it showed up in
  LBP layer changes). The wrap is now corrected only for the Deck's own controller and only from the down
  side. In Game Mode (Steam's virtual pad, read through evdev) values are passed through unchanged.
  An issue with LBP down-stick behaviour is parked, not closed (see README, Known issues).
- Rear-touch lower-left and lower-right used the same touch slot, so L3 + R3 together sent one touch.

**Packaging and install**
- The Deck archive is reproducible (sorted tar, fixed owner and mtime, no gzip timestamp), is built from
  tracked files only, and includes LICENSE and NOTICE. A tag-triggered workflow can build it and draft a
  release with `SHA256SUMS`.
- The installer no longer hangs on an unreachable `VITA_IP` (Wi-Fi check is capped at 5 s and skipped while
  the IP is still the placeholder).
- Docs: install guide, safety FAQ, known issues, a Quick start, bug-report template, SECURITY.md, and the
  [benchmarks](docs/benchmarks.md), [compatibility](docs/compatibility.md) and
  [diagnostics](docs/diagnostics.md) pages.

**Not in this release**
- **Mirror mode (the Deck's screen on the Vita) is experimental and hidden.** The code is still in the
  repository, off unless `EXPERIMENTAL_MIRROR=1` in `vitalink.conf`, and needs a separate plugin build that
  has not been validated on hardware. See [docs/mirror-setup.md](docs/mirror-setup.md). With it off,
  Select + R1 shows "Mirror isn't in this release".

### 0.4.4
- Vita screen off is now done by the plugin itself (packet byte 19, plugin `bcdDevice 0x0101`): backlight
  only, no lock screen, relit automatically when Vita Link quits or crashes or the cable is pulled.
- All libusb calls are serialized under one lock, fixing a crash on replug or exit.

### 0.4.3
- `VITA_SCREEN` setting and Select+D-pad Down toggle (first version, using vitacompanion's screen command,
  which raised the lock screen; replaced in 0.4.4).

### 0.4.2
- Select+B cycles video modes FULL (960x544 60), SMOOTH (864x488 60) and 30 FPS (960x544 30); the choice is
  remembered.

### 0.4.1
- `VIDEO_FPS` and `VIDEO_SIZE` settings to fit the Vita's USB bandwidth.
- Frame-rate and frame-gap statistics in the overlay; `vitalink_videobench.py`.

### 0.4
- Controls over the USB cable with the vitastream-vitalink plugin, with automatic Wi-Fi fallback
  (`CONTROLS=auto|usb|wifi`).
- Vendored pyusb 1.3.1; optional uaccess udev rule.

### 0.3
- Vita audio on the Deck through vitastream's USB audio, only while Vita Link is open.
- L1/R1 sent as the Vita's real shoulder buttons.

### 0.2
- Button profiles (`default`, `shooter`, `classic`) and per-button `MAP_*` overrides, including rear-touch
  corners and screen taps.
- Lighter Wi-Fi traffic: 30 Hz stick cap with adaptive back-off, `WIFI_SAVER`, ACK latency in the overlay.

### 0.1
- First release: Vita screen on the Deck over USB (V4L2 + SDL2), controls over Wi-Fi through vitacompanion,
  status overlay.

## vitastream-vitalink (plugin)

### Unreleased (repository, no firmware change)
- **Mirror mode, opt-in (`VITALINK_MIRROR=1`, bcdDevice 0x0102):** alternate setting 1 on the vendor
  interface carries the host's screen as bulk RGB565 chunks on the same OUT endpoint; the Vita
  assembles frames in any order, converts them into the panel buffer it is already showing, and
  answers EP0 vendor reads with its controller state. Default builds are unchanged.
  Design, risks and the hardware checklist: `docs/mirror.md`.
- Shared protocol conformance vectors (`tests/protocol-vectors.json`): the same file drives the
  Vita-side parser test (`tests/test_vl_protocol.c`) and the Deck app's encoder test.
- Installer core (`src/tai_config.c`): a host-tested, I/O-free checker, planner, diff, byte-preserving
  editor and verifier for `ur0:tai/config.txt`, with a backup checksum. Design and remaining on-device
  work: `docs/vita-installer.md`.
- CI: host tests for video, audio, USB, config, the input core, the protocol vectors and the installer.

### v2.3-vl3 (release pending; commit 551b28c on the `vitalink` branch)
- Audio start now runs in the plugin's own thread and retries with a bounded backoff, instead of failing once
  with `0x80027101` after a quick replug (see Vita Link 0.5.0, audio fixes; not yet confirmed on a clean install).

### v2.3-vl2
- Backlight on/off request in packet byte 19; `bcdDevice 0x0101`.
- Diagnostic builds can trace packet buttons and the SceCtrl kernel view.

### v2.3-vl1
- USB interface 4 (vendor, 64-byte interrupt OUT) for host input, injected through vitacompanion 1.11.
- 250 ms watchdog; OUT endpoint re-armed on every attach.
