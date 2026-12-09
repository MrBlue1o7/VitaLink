# Mirror inside Vita Link: design notes

> **Experimental, not in the v0.5.0 release.** Mirror is hidden by default (`EXPERIMENTAL_MIRROR=1` enables it) and has not been validated on real hardware. See [mirror-setup.md](mirror-setup.md).

Mirror sends the Deck's screen to the Vita and the Vita's buttons back to the Deck (see [mirror.md](mirror.md)).
These notes describe how it is integrated into the Vita Link Deck app and what a Vita-side app would add.
Everything here is a design or a software-tested path; none of it has run on a Vita.

## What exists

- **Deck app:** Mirror is a mode of `vitalink_app.py`, toggled with Select + R1 (F9 on a keyboard) when
  `EXPERIMENTAL_MIRROR=1`. Choosing it starts a detached headless worker (`vitalink_mirror_mode.py`, a systemd user
  unit named `vitalink-mirror`) and the app window closes back to Steam, so the game launched next is what
  gets captured. Reopening Vita Link while the worker runs offers to stop it.
- **Capture:** in Game Mode, gamescope's PipeWire video stream; in Desktop Mode, ffmpeg `kmsgrab` or `x11grab`;
  a built-in test pattern checks the link without capture.
- **Transport:** the plugin's vendor interface 4 switches to alternate setting 1 (bulk OUT, 512 bytes) and
  carries RGB565 frames in chunked records; the Vita's controller state returns on an EP0 vendor read and is
  replayed on a uinput virtual gamepad. Only one process owns interface 4 at a time: the app releases it
  before the worker claims it and reclaims it after the worker stops.
- **Vita side:** the plugin built with `VITALINK_MIRROR=1` (`bcdDevice 0x0102`) assembles frames and writes them
  into the framebuffer that the foreground app owns. There is no Vita app (VPK) yet. A standard release
  plugin does not include Mirror.

## Known problems

- The plugin writes into whatever framebuffer the foreground app owns, and that app keeps drawing, so
  flicker, half-overwritten frames, or the system dimming or sleeping the panel are all possible. The
  plugin's own docs list the display write as unverified on hardware.
- Input comes back only as buttons and sticks: no touch, no motion. There is no audio in either direction.
- Mirror and normal Vita Link both use interface 4, so they cannot run at the same time.

## A Vita-side app (proposed, not built)

A Vita app (VPK) that owns the screen would avoid fighting the foreground app, keep the Vita awake with the
normal power-tick call, decode compressed frames in user space (needed for 960x544 or 60 fps), send touch
and motion back, and play Deck audio. The kernel plugin would remain the only code that touches USB and
would export a small user-callable library (open, wait for a frame, send input, stats, close); plugin
self-drawing would stay as a fallback when no such app is running. The frame format would gain a record
type for JPEG, and the EP0 reply would grow from 16 bytes to a versioned reply.

| Risk | Effect | Mitigation |
|---|---|---|
| The USB stack rejects alternate setting 1 or the bulk 512-byte endpoint | The Vita does not enumerate with the Mirror build | Test on hardware first; keep the Mirror build opt-in; keep the previous plugin as a rollback |
| Kernel-to-user handover bugs | Crash or hang on the Vita | Small copy-only API with bounded waits behind its own build flag; hold L at boot skips plugins |
| Game Mode capture differs per SteamOS version | Black picture | Test pattern, a clear CAPTURE row, Desktop Mode fallback |
| uinput not writable by default | The game ignores Vita input | A udev rule, a doctor check, or Steam Input on the virtual pad |
| Bandwidth and CPU at 960x544 | Low frame rate | Compressed frames; default 480x272 |

## Phases (each ends on hardware with a yes/no check)

0. Hardware check of the current Mirror: build with `VITALINK_MIRROR=1`, install beside the normal plugin, run
   `vitalink_mirror.py --source test`. This shows whether alternate setting 1 enumerates, whether a test
   pattern appears and whether the EP0 reply arrives, and decides whether the transport is sound.
1. Mode inside the Deck app (built for Game Mode, software-tested only).
2. A Vita app that owns the screen, with raw RGB565 and controller input.
3. Touch and motion back to the Deck, and JPEG frames.
4. Audio from the Deck to the Vita.
