# Changelog

## Vita Link (Steam Deck app)

### 0.5.0 (in development, branch feature/visual-mapper)
- **Frame generation launcher (`run-lsfg.sh`) for Decky LSFG-VK.** lsfg-vk only hooks Vulkan swapchains
  and Vita Link draws with OpenGL, so the new `deck/run-lsfg.sh` runs Vita Link's OpenGL through Zink
  (`MESA_LOADER_DRIVER_OVERRIDE=zink`, `GALLIUM_DRIVER=zink`, `LIBGL_KOPPER_DRI2=1`) and starts it through the
  plugin's `~/lsfg` script. Steam launch option: `/home/deck/VitaLink-next/run-lsfg.sh %command%` (the
  default start keeps an empty launch option and is unchanged). `LSFG_FPS` (default 30; `off` keeps your
  Select+B mode) asks the Vita for that rate for the launch only, `LSFG_ZINK`, `LSFG_KOPPER_DRI2` and
  `LSFG_LAUNCHER` are in `vitalink.conf.example`. If `~/lsfg` is missing Vita Link starts normally.
  `last-run.log` shows a `frame generation launcher: GL=zink ...` line.
- **Frame generation: vsync and present pacing (lag, 300+ fps and overlay-freeze report).** First live test:
  the Deck showed 300+ fps and it felt laggy. The plugin's profile sets `experimental_present_mode = "mailbox"`
  (no vsync), so Vita Link's loop ran 131-179 passes a second (60 on a normal start) and lsfg-vk interpolated
  repeated pictures. `run-lsfg.sh` now gives lsfg-vk a private copy of the plugin's config with present mode
  `fifo` (`LSFG_FIFO=1`, `LSFG_CONFIG`; the plugin's file is never written), optional `LSFG_MULTIPLIER`,
  and `LSFG_PACED` / `LSFG_DEBUG`. Only when started through it, Vita Link presents on a new Vita frame or a
  screen change only (`PresentPacer`), ticks the controls about 250 times a second independently of
  presents, and logs `lsfg:` lines with `LSFG_DEBUG=1`. The overlay toggle touches no texture, renderer or window
  (a test checks the counts). A normal start is unchanged. The freeze (`zink: swapchain killed` after Select+Y)
  is not reproduced or explained yet: this removes the likely pressure; if it persists, run with `LSFG_DEBUG=1`.
  Measured with the bench: FULL 49.2, SMOOTH 60.1, 30 FPS 30.0 delivered fps, but only 25-30 distinct frames/s
  of the game on screen. Docs: README "Frame generation", INSTALL-DECK.md.
- **Fix: crunchy/distorted Vita audio right after plugging the Vita in (clean after restarting Vita
  Link).** The loopback was linked while the Vita's USB audio was still starting; PipeWire logged the
  burst as `front:2c: follower delay:656 target:384 ... resync` and the loopback's rate adaption
  started from a bad estimate. Once the Vita's packets have flowed steadily for `AUDIO_SETTLE_S`
  (default 3 s), Vita Link now reloads the loopback once per plug-in (a ~50 ms gap), which is what the
  manual restart did. `AUDIO_SETTLE_S=0` turns it off.
- **Fix: View+R1 closed Vita Link and "nothing happened" on the Vita.** Vita Link closed its window
  right after launching the Mirror worker, so a worker that failed at once (here: the Vita still ran the
  old 0x0101 plugin) died unseen. Vita Link now checks the Vita's plugin first (bcdDevice 0x0102 needed;
  0x0101 says "restart the Vita"), then shows "STARTING MIRROR..." and closes only after the worker
  writes `running` to `.mirror-status`; a failure stays on screen with its reason and normal mode
  resumes. Also fixed the virtual gamepad on SteamOS (uinput `UI_SET_*BIT` got a buffer pointer
  instead of the number: EINVAL, so Vita input would never have reached games).
- **Mirror is now a mode inside Vita Link** (Deck screen on the Vita), built for Steam Game Mode.
  View/Select + R1 (F9 on a keyboard; R1 is not sent to the Vita while View is held) releases the Vita
  (audio loopback off, NEUTRAL, controls closed, UVC capture stopped), starts a headless worker as the
  systemd user unit `vitalink-mirror` (outside Steam's process tree), and closes Vita Link's window so a
  game can be launched. The worker captures gamescope's PipeWire screen stream (`MIRROR_SOURCE`, default
  `pipewire`; falls back to a test pattern with the reason in `mirror-worker.log`) and turns the Vita's
  buttons/sticks into a virtual gamepad. It stops on View + R1 in Vita Link (shown on the "Mirror is on"
  screen when Vita Link is opened again), on SELECT + START held 2 s on the Vita, or 3 s after the Vita
  stops taking frames; `systemctl --user stop` (SIGTERM) puts the interface back to alt 0 and removes the
  pad. `START_MODE=mirror` / `--mode mirror` start straight into Mirror. The separate "Vita Link Mirror
  (Experimental)" menu entry is gone; the installer removes only the one its own copy created.
  Needs the `VITALINK_MIRROR=1` plugin build (vita-plugin d5e9b65).
- **Fix: the Vita's audio kept playing on the Deck after closing Vita Link from Steam (Game Mode).** Steam
  ends a game by killing its whole process tree, which also killed the helper meant to unload the audio
  loopback when Vita Link dies. The helper now runs as a transient `systemd --user` unit outside Steam's
  tree and watches a heartbeat on the state file (no pid), so it unloads within ~10 s of any death,
  including SIGKILL. SIGTERM/SIGHUP/SIGINT now unload the audio first, before anything else; log writes
  to a closed pipe can no longer interrupt the cleanup. Startup still removes stale loopbacks.
- `STICK_RANGE_CAP=lo-hi` (off by default), e.g. `2-253`: clamps every stick value sent to the Vita, so
  full down is 253 instead of 255. A test for LBP's layer-down; shown as `CAP 2-253` on the overlay's SENT
  line and as "range cap" in the mapper's stick inspector.
- **Vita plugin (vita-plugin 1634aa1): USB audio no longer stays silent.** The plugin started audio inside
  the USB "set alternate setting" callback; when the previous session was still stopping, the wait there
  failed (0x80027101) and was never retried, so the Deck listened to an endpoint that sent nothing (the
  Vita kept playing on its own speaker). Audio start now runs in the plugin's own thread, waits for the
  old session to stop, and retries with a bounded backoff (20 ms doubling to 500 ms, 10 tries).
- **Fix (0.5.1 regression): full UP on the left stick was sent as full DOWN ("up looks held").** In Game
  Mode the pad is Steam's virtual gamepad, which SDL names "Steam Deck Controller" 28de:1205 but reads
  through evdev, where -32768 is a real full up. The -32768 unwrap now applies only when SDL reads the
  Deck through HIDAPI (`/dev/hidraw*`), and even then only from the down side; nothing latches. The log
  and the input trace now name the pad, its device path and whether the unwrap is on.
- Audio: when the Deck is listening to the Vita's USB audio but no packets arrive (ALSA hw_ptr frozen),
  the overlay says "AUDIO: VITA SENDS NO SOUND OVER USB" and the log says so once, instead of "AUDIO ON".
- **Fix: stick pushed all the way down could reach the Vita as UP (LBP layer changes).** SDL's
  Steam Deck driver negates the raw stick Y; raw -32768 (full down) wraps to -32768 (full up). Vita Link
  now reads -32768 on a Deck stick Y axis as full down (only for the Deck's own controller).
- Input trace: `TRACE_INPUT=1` (or `--trace-input`, `VITALINK_TRACE_INPUT=1`) logs every change of what
  is sent (raw Deck sticks, sent sticks, buttons, touch) to `vitalink-input-trace.log`; the overlay's
  SENT line always shows the last state sent.
- Mapper: tapping a control selects and inspects it (no more instant bind). A selected stick shows its
  live position, deadzone and full-push rings, raw and sent values; only the D-pad moves the selection;
  binding starts with A (or the Bind button), B tap cancels, hold B 1 s binds B itself.
- Audio: when the Deck has no real output (default sink `auto_null`, e.g. the speaker amps failed to wake
  after sleep), the overlay and doctor say so instead of "AUDIO ON", and the Vita loopback moves to the
  speakers by itself when they come back.
- **Mirror mode (experimental): the Deck's screen on the Vita.** `vitalink_mirror.py` captures the
  Deck, sends 480x272 RGB565 frames over USB (the vendor interface's alternate setting 1) and turns
  the Vita's controller state into a uinput gamepad, so a game on the Deck plays handheld on the Vita.
  Setup window with a live status list, session view with fps / Mbit/s / latency / drops, `--dry-run`
  and a built-in test pattern. Needs a plugin built with `VITALINK_MIRROR=1`; see `docs/mirror.md`.
- **Doctor: "why isn't it working?"** Select + D-pad Right (F7) shows a short report in the app;
  `--doctor` prints the full version and `--doctor-report PATH` writes it to a file. It checks
  PySDL2/SDL, libusb, pyusb, the Vita's USB device and input interface, the advertised plugin version,
  the video node and camera, the audio source and the controls transport, and gives a repair step per
  failing check. IP addresses and home folders are redacted; nothing is claimed about input the Vita
  did not confirm (USB is one-way).
- Visual control mapper (Select + D-pad Up / F5): a picture of the Vita, front and rear; press-to-bind;
  unmapped inputs highlighted; a Deck outline showing the control in use; live input visualizer with the
  stick values sent; undo/redo; saved as JSON profiles in `mappings/` (old `PROFILE`/`MAP_*` still work,
  `MAPPING=off` returns to them).
- Rear-touch mode: the Deck touchscreen can drive the Vita's rear touchpad (`TOUCHSCREEN=rear`,
  Select + D-pad Left / F6, or the mapper).
- Keyboard keys can be bound in the mapper; `MOUSE=right-stick` turns mouse/trackpad motion into the Vita
  right stick.
- Stick feel: optional `ANTI_DEADZONE` and `STICK_OUTER` (defaults keep the 0.4.4 values exactly).
- Fix: rear-touch lower-left and lower-right used the same touch slot, so L3 + R3 together sent one touch.
- Installer: `VITALINK_DEST` installs a side-by-side copy with its own menu entry.
- Tests and CI: controls, mapping, doctor and cross-repository protocol conformance run on every push;
  a sandboxed installer run checks that a user's `vitalink.conf` survives an update.
- Docs: [benchmarks](docs/benchmarks.md) (evidence labels and a contribution template),
  [compatibility](docs/compatibility.md) (evidence levels, test recipe, issue form) and
  [diagnostics](docs/diagnostics.md).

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

### v2.3-vl2
- Backlight on/off request in packet byte 19; `bcdDevice 0x0101`.
- Diagnostic builds can trace packet buttons and the SceCtrl kernel view.

### v2.3-vl1
- USB interface 4 (vendor, 64-byte interrupt OUT) for host input, injected through vitacompanion 1.11.
- 250 ms watchdog; OUT endpoint re-armed on every attach.
