# Mirror inside Vita Link: design (for review, not implemented)

> **Experimental, not in the v0.5.0 release.** Mirror is hidden by default (`EXPERIMENTAL_MIRROR=1` enables it) and has not been validated on real hardware. See [mirror-setup.md](mirror-setup.md).

Status: 2026-12-03, phase 1 built for Game Mode (MrBlue1o7 chose Game Mode first and approved View+R1):
`deck/vitalink_mirror_mode.py` (worker as systemd user unit `vitalink-mirror`), the mode switch in
`vitalink_app.py`, PipeWire (gamescope) capture in `vitalink_mirror.py`. Still drawn by the plugin
(no VPK yet). The single `VitaUsb` owner from section 3 was not needed: the app releases everything
before the worker claims interface 4, and reclaims it only after the worker has stopped.

Maintainer's ask: Mirror should be **an option inside the Vita Link Deck app**, not a separate
program with its own menu entry, and probably needs **a Vita-side app (VPK)** for the
reverse direction, the way the Deck has an app for the normal direction.

## 1. What Mirror is today

Two halves, written for 0.5 and tested only on a workstation (no hardware run yet):

| Half | Where | What it does |
|---|---|---|
| Deck | `deck/vitalink_mirror.py` (925 lines), own desktop entry `vitalink-mirror.desktop` | Captures the Deck (ffmpeg `kmsgrab`, `x11grab`, or a test pattern), scales to 480x272 RGB565, cuts each frame into 8 records (20-byte `VM` header + payload) and writes them to the Vita's USB vendor interface 4 at **alternate setting 1** (bulk OUT 512 B). Every 20 ms it reads the Vita's buttons/sticks with an EP0 vendor request (`0xC1`, `bRequest 0x42`, 16 bytes) and replays them on a **uinput virtual gamepad**. Setup window with VITA / PLUGIN / CAPTURE / CONTROLS rows, live stats (fps, Mbit/s, latency, drops). |
| Vita | plugin `src/vl_mirror.c` + `src/vl_mirror_core.c`, only in a build with `VITALINK_MIRROR=1` (`bcdDevice 0x0102`) | When the host selects alt 1, pauses the controls module (cancels its request on the shared endpoint, releases everything, 60 ms grace), receives records, assembles frames (any chunk order), and converts each finished frame **straight into the buffer the panel is already scanning out** (`ksceDisplayGetFrameBuf`). Answers the EP0 read from `ksceCtrlPeekBufferPositive`. 500 ms without data = link dead. |

Important facts for the plan:

- The plugin installed on the maintainer's Vita today (`47e6eaf`, default build) does **not** include
  Mirror. Trying Mirror needs a `VITALINK_MIRROR=1` build.
- The kernel plugin writes into **whatever framebuffer the foreground app owns** (LiveArea, a
  game). That app keeps drawing its own frames every vsync, so the two fight: flicker,
  half-overwritten frames, and the system can dim or sleep the panel because no app thinks it
  is active. The plugin's own docs list "display write" as unverified on hardware.
- Input goes Vita -> Deck only as SceCtrl buttons and sticks. No touch, no motion.
- No audio either way in Mirror (the doc says the Vita's speakers stay quiet).
- Mirror and normal Vita Link both own interface 4, so today they are mutually exclusive
  processes ("close Vita Link first").

## 2. Is a Vita app (VPK) needed? Yes, with the kernel plugin kept as the transport

| Job | Kernel plugin alone | Plugin + VPK |
|---|---|---|
| USB device side (endpoints, alt setting, EP0) | yes: only kernel code can be the USB device | plugin keeps this |
| Show the picture | draws over another app's framebuffer: flicker, no ownership, unverified | **VPK owns the screen** (its own framebuffer / GXM surface), the system treats it as the running app: no fighting, no dimming |
| Keep the Vita awake while mirroring | hacky from kernel | `sceKernelPowerTick` in the app, the normal way |
| Decode compressed frames (needed for 960x544 or 60 fps) | CPU in kernel, risky | `sceJpegDecode`/AvcDecoder hardware in user space |
| Input back to the Deck | SceCtrl only | sceCtrl **plus front/rear touch and motion** (sceTouch, sceMotion) |
| Deck audio on the Vita speakers | needs an isochronous OUT endpoint and a kernel mixer tap | `sceAudioOut` in the app; the bytes still come over the plugin's bulk endpoint |
| UI on the Vita (waiting / connected / stats / quit) | none | normal LiveArea app, START = menu, PS button works |
| Safe exit | panel left with a stale frame | close the app = Mirror over |

So "reverse Vita Link" = **a VPK that is the screen and the controller**, talking to the
kernel plugin, which stays the only thing that touches USB.

How the VPK talks to the plugin: the plugin exports a small **user-callable library**
(kernel syscalls exported via the `.yml` exports, the way kubridge and vitacompanion do it):

```
vlMirrorOpen()                       -> claims Mirror (only one client), plugin stops drawing itself
vlMirrorWaitFrame(buf, size, timeout) -> copies the next complete frame (or compressed record) into user memory
vlMirrorSendInput(const VlInput *)    -> buttons, sticks, touch, motion for the next EP0 reply
vlMirrorStats(...)                    -> frames, drops, link alive
vlMirrorClose()
```

The plugin's "draw into the panel buffer" path becomes a fallback only when no VPK has opened
Mirror (or is removed). The wire format to the Deck stays `VM` v1 for raw RGB565; a new record
type (the header already has a type byte) carries JPEG frames. The EP0 reply grows from 16 to
a versioned 64-byte reply when the VPK is present (touch slots, motion), old hosts keep reading
the first 16 bytes.

A Wi-Fi-only VPK (no plugin changes, sockets) is possible but gives worse latency and puts
Mirror on a different transport from the rest of Vita Link; not recommended as the main path.

## 3. Folding Mirror into `vitalink_app.py`

### Entry and hotkey
- **Overlay/menu entry**: a "Mode" row in the app: `VITA -> DECK` (today) / `DECK -> VITA (Mirror)`.
- **Hotkey**: View + R1 toggles Mirror (View + D-pad and View + face buttons are taken;
  R1 is free today; **MrBlue1o7 approved View/Select+R1 on 2026-12-03**; it would be added to `SELECT_COMBO_SHADOWED` so the mapper warns about it). F9 on a keyboard.
- **Command line / conf**: `--mode mirror`, `START_MODE=normal|mirror` in vitalink.conf.
- The separate `vitalink-mirror.desktop` entry goes away (install-deck.sh stops creating it,
  and removes the old one only from the side-by-side copy it owns).

### One owner of the USB device
Today `UsbInputSender` (controls, alt 0) and `MirrorLink` (frames, alt 1) are separate classes
that each open the device. In the app they become one `VitaUsb` owner with two personalities:

1. Leaving normal mode: send NEUTRAL, stop the controls thread, stop the V4L2 capture (UVC
   stream idle), unload the audio loopback, then `set_interface_altsetting(4, 1)` under
   `USB_LOCK`.
2. Mirror running: frame writer thread + 20 ms EP0 poll; Vita input -> uinput pad.
3. Leaving Mirror: alt 0, resume controls (handshake as in 0.4 Controls), restart capture and
   audio.
All of it reuses existing code: `vitalink_mirror.py` keeps its classes (Source, MirrorLink,
VirtualPad, Stats) and becomes a module the app imports; its `main()` stays as a CLI for
debugging only.

### The Game Mode problem (the biggest design point)
In Steam Game Mode only one "game" is in front. If Vita Link is the game, the Deck screen that
Mirror captures is Vita Link itself. Mirror must therefore keep running **after Vita Link's
window goes away** while MrBlue1o7 launches the real game from Steam:

- Choosing Mirror starts a **headless mirror worker** (same code, no window) as a detached user
  process, then the app's window closes back to Steam with a toast "Mirror running: launch a
  game; open Vita Link again to stop".
- Opening Vita Link while the worker runs shows "Mirror is running - Stop / Keep" (it talks to
  the worker over a Unix socket in `$XDG_RUNTIME_DIR/vitalink/`).
- Capture in Game Mode: gamescope publishes its output as a **PipeWire video stream**; that is the
  sanctioned way to read the composited screen (no `/dev/dri` permissions, no X11). ffmpeg
  `kmsgrab` stays as the Desktop Mode fallback, the test pattern as the "link works" check.
- The worker exits when the Vita is unplugged, the VPK quits, or Vita Link says stop.

### What the user sees
1. Vita: start the "Vita Link Mirror" app (VPK). It shows "Waiting for the Deck... plug in USB".
2. Deck: Vita Link -> View + R1 (or Mode -> Mirror). Checks run (plugin 0x0102? VPK connected?
   capture? uinput?) with the same green/amber/red rows as the doctor, one repair line each.
3. Picture appears on the Vita; Deck window steps aside; launch any game; play on the Vita.
4. Stop: quit the VPK, or reopen Vita Link and press Stop.

## 4. VPK responsibilities (Vita side, user mode)
- Own the display: 960x544 framebuffer (or GXM texture scaled from 480x272 / 720x408),
  vsync-paced, letterboxing for 16:10 Deck output.
- Decode: raw RGB565 first (works with today's protocol), then JPEG via the hardware decoder.
- Input: sceCtrl (all buttons, both sticks), front/rear touch, motion; sends at 125-250 Hz.
- Power: keep awake while connected, release when idle.
- Audio (phase 4): PCM from the Deck -> `sceAudioOut`.
- UI: status (waiting / connected / fps / latency), START menu (quit, stats, scaling), PS-button
  safe.
- Safety: never touches config.txt or files outside its own `ux0:data/VitaLinkMirror/`.

## 5. Risks
| Risk | Effect | Mitigation |
|---|---|---|
| SceUdcd rejects alt 1 / bulk 512 on interface 4 | Vita does not enumerate with the Mirror build | test on hardware first with `VITALINK_INPUT_BULK=1`; keep Mirror build opt-in; rollback = old skprx (backups exist) |
| Kernel <-> user handover bugs | crash or hang on the Vita | small API, copy-only, bounded waits; build the plugin API behind its own flag; hold-L-at-boot rollback documented |
| Game Mode capture (gamescope PipeWire) behaves differently per SteamOS version | black picture | test pattern + clear CAPTURE row; Desktop Mode fallback |
| One-game-at-a-time in Game Mode | Mirror stops when Vita Link closes | detached worker (section 3) |
| uinput not writable on SteamOS by default | game ignores Vita input | udev rule shipped in `deck/`, doctor check; or Steam Input on the virtual pad |
| Bandwidth/CPU at 960x544 | low fps | JPEG path; default 480x272 |
| Two features fighting for interface 4 | lost controls or frames | single `VitaUsb` owner, explicit mode switch under `USB_LOCK` |

## 6. Phased plan (each phase ends on hardware with a yes/no check)
0. **Hardware check of today's Mirror** (no new code): build `VITALINK_MIRROR=1`, install side by
   side, run `vitalink_mirror.py --source test`. Answers: does alt 1 enumerate, does a test
   pattern appear, does the EP0 reply arrive. Decides whether the transport is sound.
1. **Mode inside the app (Deck only)**: `VitaUsb` owner, View + R1 / menu, detached headless
   worker, remove the separate desktop entry. Still drawn by the plugin. Tests: mode switch
   sequencing (NEUTRAL before alt 1, capture/audio stopped and restarted), worker socket.
2. **VPK v1**: owns the screen, raw RGB565 from the plugin's user API, sceCtrl input. Plugin gets
   the user library; plugin self-drawing becomes the fallback.
3. **VPK v2**: touch + motion back to the Deck (uinput touch/IMU or Steam Input), JPEG frames.
4. **Audio** Deck -> Vita.

## 7. Open questions
1. Game Mode or Desktop Mode first for Mirror? (Game Mode needs the detached worker.)
2. Is View + R1 OK for the Mirror hotkey?
3. Should phase 0 (hardware check with a Mirror plugin build) happen before any new code? Recommended.
