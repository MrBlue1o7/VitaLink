# Vita Link — Steam Deck install

Vita Link shows your PS Vita's screen full screen on the Steam Deck and plays its sound, over one USB
cable. Controls go back to the Vita over the same cable (vitastream-vitalink plugin) or over Wi-Fi
(vitacompanion). Nothing is installed system-wide: no root, no pacman, no read-only changes. Everything
lives in `~/VitaLink`, so SteamOS updates won't remove it.

You need: the Vita set up as described in the main README, the Vita plugged into the Deck (USB-C hub or
adapter + micro-USB cable on the Vita Slim), and `vitalink-<version>-x86_64.tar.gz` from the releases page. The Vita needs the
`vitastream_vitalink.skprx` from [vitastream-vitalink v2.3-vl2](https://github.com/MrBlue1o7/vitastream-vitalink/releases/tag/v2.3-vl2)
(see the main README, step 1).

## Install
1. Copy the archive to the Deck (download it in Desktop Mode, or send it with Warpinator, scp, a USB stick...).
2. In Desktop Mode, open **Konsole** (the terminal app, in the application launcher) in the folder with the
   archive and run:
   ```
   tar xzf vitalink-<version>-x86_64.tar.gz
   ./VitaLink-<version>/install-deck.sh
   ```
3. Read the check lines it prints (SDL OK, Vita video, Vita commands, pyusb/libusb).
4. Add it to Steam: **Steam > Games > Add a Non-Steam Game to My Library**, tick **Vita Link**, then
   **Add Selected Programs**.

To update, run the new version's `install-deck.sh` the same way; your `vitalink.conf` is kept.

## Controller layout (important)
Launch Vita Link **through Steam** (Game Mode, or from your Steam library in Desktop Mode) so Steam gives
it a gamepad. In Vita Link's controller settings choose the template **Gamepad with Mouse Trackpad**:
- Right trackpad moves a yellow cursor; clicking it touches the Vita's front screen there.
- Optional: set Left trackpad click to **Right Mouse Click** = rear touch at the cursor.
Steam's Desktop Mode layout can turn the B button into the Escape key. Vita Link does not quit on
Escape, with or without a gamepad. Close the window, or hold Select + Start for 1.5 seconds.
(An early build did quit. That path is covered by a test and has not been re-checked on a Deck.)

## Controls
| Deck | Vita |
|---|---|
| A / B / X / Y | Cross / Circle / Square / Triangle |
| L1 / R1 (bumpers) | L / R (sent as the Vita's real shoulder buttons, new in 0.3) |
| D-pad, Start | D-pad, Start |
| Select (tap) | Select (sent when you let go) |
| Left / right stick | Left / right stick (deadzone 15%) |
| Touchscreen | Front touch (up to 3 fingers) |
| Trackpad click (mouse) | Front touch at cursor; right click = rear touch |
| L2 / R2 | Rear touch upper-left / upper-right (PS TV style) |
| L3 / R3 | Rear touch lower-left / lower-right |
| Select + X | PS button |
| Select + Y | Show / hide status overlay |
| Select + A | Sharp / smooth scaling |
| Select + B | Video mode: FULL / SMOOTH / 30 FPS (0.4.2) |
| Select + D-pad Down | Vita's own screen off / on (0.4.3) |
| Select + D-pad Up | Visual control mapper (F5 on a keyboard, 0.5) |
| Select + D-pad Left | Deck touchscreen drives the Vita front / rear touch (F6, 0.5) |
| Select + D-pad Right | Doctor: why isn't it working? (F7, 0.5) |
| Hold Select + Start 1.5 s | Quit Vita Link |

Settings live in `~/VitaLink/vitalink.conf` (Vita IP, smooth or sharp, profile, button map, Wi-Fi saver, log).
Last run log: `~/VitaLink/last-run.log`. See the mapping in effect: `~/VitaLink/vitalink_app.py --print-map`.

## Remapping (0.2)
**1. Steam Input (easiest, per game feel).** Vita Link reads the *gamepad Steam gives it*, so anything you
remap in Steam (Game Mode > Vita Link > controller icon > Edit Layout) changes what the Vita gets.
Think of it as: Deck control → (Steam) → Xbox-style button → (Vita Link) → Vita button.
Vita Link's default table, Xbox-style button → Vita:
A→Cross, B→Circle, X→Square, Y→Triangle, LB→L, RB→R, LT→rear touch upper-left, RT→rear touch upper-right,
L3/R3 (stick clicks)→rear touch lower-left/right, D-pad→D-pad, Start→Start, Back/View→Select.

Recommended **shooter layout** in Steam (CoD Declassified, Killzone Mercenary, Resistance, Uncharted):
- Buttons & triggers: Right Trigger → *Right Bumper*, Left Trigger → *Left Bumper* (full-pull, or "soft pull"
  if you like a hair trigger). Now R2 fires (Vita R) and L2 aims (Vita L).
- Right Bumper → *Right Trigger*, Left Bumper → *Left Trigger* (so bumpers do rear touch: CoD hold breath).
- Back grips (L4/R4/L5/R5) are free in Steam: e.g. R4 → *Right Stick Click* (rear touch lower-right),
  L4 → *Left Stick Click*. Save it as "Vita Link – Shooter" and pick it per game.
**2. vitalink.conf (no Steam needed).** `PROFILE=shooter` does the same swap inside Vita Link
(triggers = Vita L/R, bumpers = rear touch). Or set single buttons, e.g. `MAP_RT=r1`, `MAP_R3="front:1700,900"`
(tap the screen at a spot, handy for CoD's knife/grenade icons). Restart Vita Link after editing.
Don't do both swaps at once (Steam swap + PROFILE=shooter cancel out).

## Online games / Wi-Fi (0.2)
The overlay (Select+Y) now shows **ACK med/max ms** (time for the Vita to confirm a command) and **sends/s**.
Healthy: under ~15 ms. Vita Link sends stick moves at most 30×/s now (v0.1: 60) and drops to 20 or 12×/s
by itself when the Vita answers slowly; a red **WIFI SLOW** badge appears when that happens.
If online games still lag or kick you, set `WIFI_SAVER=1` (20×/s sticks, bigger deadzone).
For troubleshooting set `VITALINK_LOG=1`: every command and its ack time goes to `~/VitaLink/vitalink.log`.

## Good to know
- While Vita Link is open it holds vitacompanion's command port (1338); other tools that use it wait until you quit.
- If a button ever seems stuck after a Wi-Fi drop, quit and reopen Vita Link (it sends "release all").
- Don't press the Vita's Power button while streaming: it puts the Vita to sleep and stops the stream.

## Vita audio (0.3, needs the vitastream plugin on the Vita)
Vita Link plays the Vita's sound through the Deck **only while the app is open**. When it starts it
connects the Vita's USB audio to your current speakers/headphones (about 30 ms delay); when you quit it
disconnects again, even if the app crashed. Plug the Vita in before or after starting; it picks it up
within 2 s. Settings in `vitalink.conf`: `AUDIO=on|off`, `AUDIO_LATENCY_MS=30`.
The app routes that audio with a temporary PipeWire loopback (`pactl`); it does not
install any files under `~/.config/wireplumber`.

## v0.4: controls over the USB cable

With the vitastream-vitalink plugin on the Vita, Vita Link sends the controls through the same
USB cable as the picture and sound (HUD: `USB OK`). Without it, or if the Deck may not open the
Vita's USB device, it uses Wi-Fi exactly like v0.3 (HUD: `NET OK`). Never both at once.
`CONTROLS=auto|usb|wifi` in vitalink.conf.

Try it first without any extra permission: the overlay says `USB OK` when wired controls work. The
maintainer has only checked this on one Deck (SteamOS 3.9.5), so whether a stock install needs the udev rule
below is **unverified**. Please say in your report which it was.

If the overlay stays on `NET OK` (Wi-Fi fallback) or the installer reports that
libusb cannot open the Vita, install the udev rule once. These commands need
root; type your sudo password yourself when prompted:

```
sudo cp ~/VitaLink/70-vitalink-vitastream.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger
```

Then unplug the Vita and plug it back in. To remove the rule later:

```
sudo rm /etc/udev/rules.d/70-vitalink-vitastream.rules
sudo udevadm control --reload-rules
```

## v0.4.4: Vita screen off while streaming
`VITA_SCREEN=auto` (default) turns the Vita's backlight off once the video shows on the Deck. Select + D-pad Down
(F4 on a keyboard) toggles it. It is done inside the Vita Link plugin over the USB cable (SceOled/SceLcd backlight,
the same as vitastream.cfg screen=off), so there is no lock screen and the Vita never sleeps because of it.
The Vita turns its screen back on by itself when Vita Link quits or crashes, or the cable is pulled.
Needs USB controls (CONTROLS=auto/usb) and the Vita Link plugin build with bcdDevice 0x0101 or newer;
otherwise the overlay says what is missing and nothing is sent. (v0.4.3 used vitacompanion `screen off`,
which raised the lock screen; that is gone.)

## Frame generation (Decky LSFG-VK), optional, off by default

Nothing below is used unless you start Vita Link through `run-lsfg.sh`; the normal start does not change.

Needs: the Decky LSFG-VK plugin set up (its `~/lsfg` script; built against 0.12.2), Lossless Scaling installed
from Steam, Game Mode. In Steam, open the Vita Link shortcut's Properties and set the launch options to
exactly (your own install folder, nothing else):

    /home/deck/VitaLink/run-lsfg.sh %command%

`run-lsfg.sh`:
- runs Vita Link's OpenGL through Zink, because lsfg-vk only sees Vulkan;
- writes a **private copy** of the plugin's lsfg config (`.lsfg-vk.private.toml`, next to the app) with present
  mode `fifo` (vsync) and points `LSFG_CONFIG` at it. The plugin's mailbox mode has no vsync and made Vita Link spin
  at 150+ passes a second; `~/.config/lsfg-vk` is only read, never changed;
- asks the Vita for 30 fps for that launch (30 x 2 = 60 on the Deck's 60 Hz screen: 30 real plus 30 generated);
- starts Vita Link through `~/lsfg`. Flow scale and the profile are the plugin's; `LSFG_MULTIPLIER` can override the
  multiplier in the private copy.

In this mode Vita Link presents only on a new Vita frame or a screen change, and the controls tick on their own
(about 250 a second). Do not type the Zink variables or `~/lsfg` into the launch options: Steam mangles them.

Settings (`LSFG_FPS`, `LSFG_FIFO`, `LSFG_MULTIPLIER`, `LSFG_PACED`, `LSFG_ZINK`, `LSFG_KOPPER_DRI2`, `LSFG_DEBUG`,
`LSFG_LAUNCHER`) are in `vitalink.conf.example`.

Latency: 2x frame generation holds back about one source frame (33 ms at 30 fps) plus a vsync interval, an estimate,
not a measurement. SMOOTH mode (Select+B) gives 60 fps with no frame generation and no added delay if the Vita game
itself runs at 60. A whole multiplier cannot do 50 -> 60 with about 10 generated frames; that needs an adaptive mode
this plugin version does not have.

Check: `last-run.log` shows `GL=zink Vulkan ...`, `frame generation lsfg config: private copy ... fifo` and
`lsfg-vk: Loaded configuration ...` and no `! Present Mode:` line (lsfg-vk prints it only for a non-vsync mode;
the plugin's mailbox profile printed `! Present Mode: 1`). For trouble, start once with `LSFG_DEBUG=1` (in `vitalink.conf`): an `lsfg:` line a
second (control ticks, presents by cause) and Vulkan/Mesa logging go into `last-run.log`.

Rollback: clear the shortcut's launch options. The installer does not make a backup of the previous version. To
go back to an older version, download that release's archive and run its `install-deck.sh`; your `vitalink.conf`
is kept.
