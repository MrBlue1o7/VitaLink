# Vita Link controls: audit and design for a visual Vita mapper (v0.5)

Status: design written 2026-12-02 (America/New_York), then built on branch `feature/visual-mapper`
(MrBlue1o7 approved building without a separate review). **Verified** = read in the code or tested by
the automated/headless tests. **Proposed** = not built yet. **Hypothesis** = not proven.
Line numbers in the audit refer to VitaLink `main` at `9ea262c` (app v0.4.4) and
vitastream-vitalink at `b5e4586` (plugin v2.3-vl2), unless marked otherwise.

![Mapper, front view](images/mapper/mapper-live.png)

---

## 1. How controls work today (audit, verified)

### Direction and transport
- Controls go **Deck to Vita only**. The Vita sends video (UVC) and audio (UAC) to the Deck; the Deck
  sends input on a 5th USB interface, vendor class `0xFF/'V'/'L'`, interrupt OUT, 64-byte packets
  (`vitastream-vitalink/include/vl_input_proto.h` lines 33-49; `VitaLink/docs/protocol.md`).
  Nothing comes back from the Vita on that interface, so the Deck cannot know which game is running.
- Wi-Fi fallback: text commands to vitacompanion port 1338 (`vitalink_app.py` class `VitaLink`, lines 158-386).
- `Controls` (lines 388-510) picks one transport with a release-before-switch handshake.
- On the Vita, the plugin diffs each packet and calls vitacompanion 1.11's kernel API
  (`vl_input_core.c` `vl_input_apply`, lines 52-85). Watchdog: 250 ms with no packet releases everything
  (`vl_input_core.h` line 61, `vl_input_watchdog_expired` lines 104-107).

### What the packet can carry
Buttons (17 bits, mask `0x1FFFF`), two sticks (0-255, 128 centre, with an active bit), **4 front and 4 rear
touch slots** (x 0-1919, y 0-1087), a backlight byte. **No motion (gyro/accelerometer) field.**

### Mapping today
- Deck controls are SDL GameController buttons after Steam Input (`PAD_NAMES`, lines 558-571).
  L2/R2 are digital at `TRIGGER_THRESHOLD = 16000` (line 569).
- Vita targets: button names, 4 rear-touch corners, `front:X,Y` taps (`parse_target`, lines 590-606).
- Three hard-coded presets in Python (`PROFILES`, lines 577-588), chosen with `PROFILE=` and overridden per
  button with `MAP_<BUTTON>=` in `vitalink.conf` (`build_mapping`, lines 625-644). The file is flat
  `KEY=VALUE` (`read_conf`, lines 608-623). No per-game profiles, no UI: `--print-map` prints the result.
- Keyboard: fixed `KEYMAP` (lines 646-650) and fixed stick keys.
- Touch: Deck touchscreen fingers go to **front** touch slots 0-2 (lines 905-915, cap of 3 at line 912;
  lines 1001-1003). Raw trackpads and right mouse button go to **rear** touch slot 3 (lines 928-933, 999-1000).
  Mapped taps/zones win over fingers on the same slot (line 1005).
- Sticks: radial deadzone, rescaled (`stick_value`, lines 655-663). Left stick always drives the Vita left
  stick, right drives right (lines 992-995). Deadzone 0.15 (0.20 in Wi-Fi saver).
- Hotkeys: View(Select) is a modifier, sent to the Vita only as a tap when released without a combo
  (line 971). Select+X PS, +Y overlay, +A scaling, +B video mode, +D-pad Down screen. Hold Select+Start
  1.5 s quits (line 967). While Select is held, the Deck controls in `combo_names` (line 973) are not
  forwarded.

### Problems found (verified)
1. `REAR_ZONES` (line 575) puts **rear-ll and rear-lr on the same slot 2**. With the default profile,
   holding L3 and R3 together sent only one rear touch. (Fixed in v0.5.)
2. The comment at line 576 says fingers get slots 0-1, but line 912 allows three fingers (slots 0-2), so a
   mapped `front:` tap (slot 2) can replace a third finger. (Documented, unchanged.)
3. Trackpad/right-click rear touch (slot 3) shares a slot with rear-lr now that rear-lr has its own slot;
   the mapped zone wins while both are held. (Documented.)
4. Mapping lives in Python and a flat text file; no way to see it, test it live, or switch per game.

### The libusb controls crash (NEL-10): not in the mapping code
Mapping is pure Python and never touches libusb. 0.4.4 serialises every libusb call under `USB_LOCK`
(`vitalink_usbinput.py` line 52). **Hypothesis** for the remaining crash: in `_open_locked`
(lines 198-236), the `stock-plugin` and `busy` errors raise `UsbUnavailable` inside the `try`, which the
`except usb.core.USBError` does not catch, so `dispose_resources` is not called and the opened handle is
left to pyusb's garbage-collector finalizer, which can run on any thread outside `USB_LOCK`. Proposed fix:
dispose under the lock before re-raising. Not changed in v0.5 (out of scope, needs a hardware replug test).

## 2. What the best mappers do (sources)

| Product | What it does well | Source |
|---|---|---|
| Steam Input | Action sets (whole layouts) vs action layers (small overlays); mode shifts while a button is held; activators (long press, chord); community configs. | [Action Set Layers](https://partner.steamgames.com/doc/features/steam_controller/action_set_layers?language=english), [Mode Shifting](https://partner.steamgames.com/doc/features/steam_controller/mode_shifting), [Steam Deck visual guide](https://steamcommunity.com/sharedfiles/filedetails/?id=2804823261) |
| reWASD | The device picture sits in the centre; click a control, then choose its mapping. Up to 10 Shift layers, each colour-coded, unassigned controls inherit from Main; an emergency "remap off" combo. | [Workspace](https://help.rewasd.com/interface/workspace.html), [Shift mode](https://help.rewasd.com/basic-functions/shift-mode.html), [Rapid fire](https://help.rewasd.com/mapping-features/rapid-fire.html) |
| 8BitDo Ultimate Software | Controller picture mirrors the new layout; live, real-time view of stick/trigger deadzones while you move them. | [GameSpot review](https://www.gamespot.com/articles/8bitdo-sn30-pro-plus-a-programmable-switch-and-pc/1100-6468971/), [8BitDo support](https://support.8bitdo.com/ultimate/ultimate-bluetooth-controller.html) |
| Xbox Accessories | Pick a button on the picture, choose "Map to"; also "press and hold a button, then press the one to map"; swap sticks/triggers as one toggle; restore default. | [Windows Central](https://www.windowscentral.com/how-remap-xbox-one-controller-buttons-windows-10), [GameAccess](https://gameaccess.info/how-to-remap-controllers-on-console-video/) |
| DS4Windows | Auto Profiles per program or window title, with priority order and "revert to default on unknown". | [DS4Windows guide](https://pav-osmolski.github.io/DS4Windows/docs/user-guide/) |
| AntiMicroX | The live controller view reacts to presses before you assign anything; unassigned controls read "[NO KEY]". | [AntiMicroX guide](https://antimicrox.cc/how-to-use-antimicrox/), [AddictiveTips](https://www.addictivetips.com/ubuntu-linux-tips/bind-keyboard-controls-to-controller-linux/) |
| RetroArch | Remap files layered game > content directory > core; each file stores only the differences. | [Libretro overrides](https://docs.libretro.com/guides/overrides/) |
| Moonlight/Sunshine | Forward motion and touchpad to the host as a DS4 so games get them natively. | [Sunshine config](https://docs.lizardbyte.dev/projects/sunshine/latest/md_docs_2configuration.html) |
| PS TV (Vita's own mapping) | Touch pointer: L3 front pointer, R3 rear pointer, move with a stick, confirm with L2/R2. | [PS TV user's guide](https://manuals.playstation.net/document/en/pstv/game/touchpointer.html) |

Principles taken from them:
1. **The target device is the picture** (reWASD, Xbox): here the Vita is the centre, because the question a
   player asks is "what on my Deck does Triangle?".
2. **Show gaps loudly** (AntiMicroX "[NO KEY]"): unmapped Vita inputs pulse amber.
3. **Press-to-bind** (Xbox, reWASD hook mode): never make people pick from a list of names.
4. **Live feedback before and after binding** (8BitDo, AntiMicroX): every press lights up both pictures,
   and the panel shows the exact 0-255 value being sent.
5. **Layers inherit, sets replace** (Steam, reWASD): later layers should only store differences.
6. **Per-app auto switching with a clear fallback** (DS4Windows, RetroArch).
7. **An escape hatch that can't be remapped** (reWASD emergency combo).
8. **Undo everything; restore default is one action** (Xbox).

## 3. Goals
- A Vita-first visual mapper that works with the Deck's controls alone, in Game Mode and Desktop Mode.
- Never strand the player: a fixed escape combo, safe fallbacks on any bad file, nothing sent to the Vita
  while editing.
- Keep 0.4.x behaviour as the default; old `PROFILE`/`MAP_*` settings keep working.
- No invented hardware facts: the Vita drawing is schematic, not to scale.

## 4. User stories
- *As a Deck player*, I open the mapper with View + D-pad Up, see the Vita, and immediately spot the amber
  inputs that nothing drives.
- I pick Triangle, press R2 on the Deck, and the chip on Triangle now reads "R2". If R2 drove a rear-touch
  corner before, that corner turns amber, and a toast tells me what moved. L1 undoes it.
- I flip to the rear view (Y) and bind the four rear-touch quadrants to the back grips.
- In LittleBigPlanet I switch the Deck touchscreen to drive the Vita's **rear** touchpad (View + D-pad Left)
  to push platforms from behind, then switch back.
- I push the Deck stick and watch the Vita stick dot move and the exact value sent (e.g. "X 128 Y 255").
- With a keyboard and mouse docked, I bind keys by pressing them, and can make the mouse tilt the right stick.
- Motion: I can see it's not available yet instead of wondering.

## 5. UI (built; screenshots from the headless renderer)
Layout on the Deck's 1280x800 screen:
- **Centre: the Vita**, front or rear view, with the Vita's own markings (△ ○ ✕ □, arrows, L/R, PS,
  SELECT/START). Each input carries a chip naming the Deck control that drives it; amber "!" when unmapped.
  The front screen shows the live game (dimmed) with a 3x3 grid of optional tap points; the rear view shows
  the four rear-touch quadrants and a locked "Motion: not yet" tile.
- **Bottom left: the other side, small**, with its own amber marks; tap it (or Y) to flip.
- **Top right: a smaller Steam Deck outline**. The Deck control bound to the selected Vita input glows blue;
  anything pressed glows green (live visualizer).
- **Right panel**: name of the selected input, "Driven by", conflicts ("R1 also drives ..."), hotkey notes
  ("View + A is a Vita Link hotkey"), live stick values, and the list of unmapped inputs.
- **Capture dialog**: "Press the Deck control for Triangle", with a 5-second bar. It waits until every button
  is released first, so the A that opened it can't bind itself. View or Esc cancels.
- Controls: D-pad/left stick move the focus (spatial navigation), A bind, X clear, Y flip, L1 undo, R1 redo,
  Menu save and apply, B back (asks once if unsaved). Mouse or touch: tap an input to bind it. Keyboard:
  arrows, Enter, Del, Tab, Ctrl+Z/Y/S, Esc.
- **Escape**: hold View + Menu for 1.5 s quits Vita Link from anywhere, including the mapper. It reads the
  raw Deck buttons, so no mapping can remove it.

| | |
|---|---|
| ![](images/mapper/mapper-front.png) | ![](images/mapper/mapper-rear-unmapped.png) |
| ![](images/mapper/mapper-capture.png) | ![](images/mapper/mapper-rear-touchscreen.png) |

### Toolkit decision
| Option | Game Mode | Desktop Mode | Cost | Verdict |
|---|---|---|---|---|
| **In-app SDL2 screen** (chosen) | Same window as the game, controller-first, no focus juggling under gamescope | Same | SDL2_gfx, SDL2_ttf and SDL2_image are already inside the bundled `pysdl2-dll` 2.32.10 wheel (verified: the wheel ships `libSDL2_gfx`, `libSDL2_ttf`, `libSDL2_image`, and `IMG_LoadSVG_RW`) | Best fit: zero new dependencies |
| PySide6/Qt | Second window; awkward under gamescope | Good | Large download, not on SteamOS | No |
| GTK | Second window | OK | System GTK + PyGObject not guaranteed on SteamOS | No |
| Web UI | Needs a browser on top of the game | OK | Local server | No |
| Decky plugin | Quick-access menu only, needs Decky Loader | n/a | React + separate install | Later, for a one-tap profile switcher only |

Text uses the system's sans font through fontconfig (Noto on the box); if none is found it falls back to
the app's built-in bitmap font.

## 6. Data model (built: `deck/vitalink_mapping.py`)
```json
{
  "schema": "vitalink.mapping", "version": 1,
  "name": "lbp", "based_on": "default",
  "titles": ["(Vita title IDs, for auto-switch later)"],
  "options": {"touchscreen": "rear"},
  "bindings": {
    "cross": ["A"], "triangle": ["RT"], "l1": ["LB"],
    "left_stick": ["LEFT_STICK"], "right_stick": ["RIGHT_STICK"],
    "rear_ul": ["PADDLE2"], "front_mc": ["R3"], "circle": ["B", "KEY:Space"]
  }
}
```
- **Vita-first**: keys are Vita inputs (what the picture shows); values list the Deck sources. One Deck
  control may still drive several Vita inputs (old `MAP_RB="r1+rear-ur"` files load and show a warning).
- Sources: Deck buttons (`A`..`PADDLE4`, `LT`/`RT` digital), `LEFT_STICK`/`RIGHT_STICK`, `KEY:<SDL name>`.
  `BACK` (View) is reserved for hotkeys; Vita Select is shown as fixed ("View tap").
- Old settings convert both ways: `Profile.from_spec()` and `to_spec()`. The app turns a saved profile back
  into exactly the `{deck control: "token+token"}` spec it used in 0.4.x, so the input path is unchanged;
  tests prove the round trip is identical for all three presets and for `MAP_*` overrides.
- Files: `~/VitaLink/mappings/<name>.json`, atomic write, previous file kept as `.bak`, `.active-mapping`
  names the one in use. `MAPPING=off` in `vitalink.conf` ignores them; `--profile` on the command line
  also ignores them. A broken or newer-version file falls back to `PROFILE`/`MAP_*` with a message.
- Proposed for later (not built): layers (`"layers": {"shift": {"hold": "PADDLE3", "bindings": {...}}}`,
  inheriting from the base, Steam/reWASD style), turbo, chords, per-stick curves, and auto-switch by
  title ID.

## 7. Rear-touch mode (built)
- **Plugin support: verified, no plugin change needed.** The packet already has 4 rear slots
  (`vl_input_proto.h` lines 43, 46), the plugin applies port 1 = rear (`vl_input_core.c` lines 71-81), and
  vitacompanion 1.11 accepts `VITACOMPANION_TOUCH_REAR` in `vitaCompanionKernelSetTouch`
  (`vitacompanion/kernel/main.c` line 430, range check up to `VITACOMPANION_TOUCH_MAX_X/Y` 1919/1087).
- `TOUCHSCREEN=front|rear` in `vitalink.conf`, `--touchscreen`, View + D-pad Left (F6) while playing, and the
  "Deck touchscreen" chip in the mapper (saved in the profile's `options`). Switching lifts all fingers
  first so nothing sticks.
- Fingers use rear slots 0-2 in rear mode; a mapped rear zone on the same slot wins while held.
- **Hypothesis to check on hardware**: the real rear panel may report a smaller coordinate range than the
  front; vitacompanion passes values through unchanged, so a touch near the top or bottom edge might land
  outside what a game expects. If that shows up, scale y for the rear port on the Deck side.

## 8. The LittleBigPlanet "stick down doesn't register" report
**Confirmed by tests (no hardware):**
- A full Deck push down (SDL axis +32767) becomes Vita Y **255** in 0.4.4 and in v0.5; full up (-32768)
  becomes 0; left/right 0/255. Up and down pushes of the same size land within one step of each other
  around 128 (the 0..255 range has 128 steps up and 127 down, and rounding absorbs it).
- The v0.5 `stick_value` gives **exactly** the 0.4.4 values with default settings (625 points x 5 deadzones).
- The USB packet carries 255 to the Vita (byte 13), the plugin passes it through when active
  (`vl_input_core.c` lines 31-33), vitacompanion accepts 0-255 (`main.c` line 413 onward) and its Wi-Fi
  parser accepts up to 255 (`src/input_parse.c` lines 120-125).
- D-pad down: forwarded as Vita Down, except while View is held (View + Down is the screen hotkey,
  line 963/973). Unchanged.
- No sign inversion: SDL reports down as positive and the Vita expects larger values for down.

**So the root cause is not proven.** I found no direction-specific bug in the conversion, the packet, the
plugin or vitacompanion. Remaining **hypotheses**, in order of likelihood:
1. *Two deadzones add up.* The Deck side has a 0.15 scaled radial deadzone, so a light push sends values
   close to 128; the game then applies its own deadzone on top. A move that needs a firm push (LBP uses
   up/down on the stick to change layers) can need more travel than expected. Fix shipped: optional
   `ANTI_DEADZONE` (output starts at that fraction) and `STICK_OUTER` (full push reached earlier). Both
   default to the old behaviour.
2. *Hard pushes click the stick.* In the default profile, L3/R3 are rear-touch corners. Before v0.5, L3 and
   R3 also shared one rear slot. An accidental L3 click while pushing down sends a rear touch, which LBP
   uses. Fixed part: each corner now has its own slot. Try binding L3 to something harmless in the mapper.
3. *The Deck stick may not reach the very edge* in some directions on a given unit. The mapper's live
   readout ("Sent to Vita now: X 128 Y 255") answers this in seconds.
**How to settle it on hardware:** open the mapper (View + D-pad Up), select the Vita left stick, push down:
if it reads Y 255, the Deck side is fine and the game's threshold is the issue (try `ANTI_DEADZONE=0.2`).

## 9. Keyboard and mouse (built)
- Press-to-bind accepts keyboard keys (`KEY:<name>`); bound keys work in game on top of the built-in keys.
- `MOUSE=right-stick` (or `--mouse right-stick`): mouse/trackpad motion tilts the Vita right stick, gain
  `MOUSE_GAIN` (0.08 per pixel per event), recentring 50 ms after the mouse stops. Clicks still touch.
  These values are starting points, not measured.

## 10. Phases
**v0.5 (built on `feature/visual-mapper`):** visual Vita mapper (front/rear, unmapped highlight, Deck
outline, live visualizer, press-to-bind, conflict notes, undo/redo, save/apply, escape combo), JSON
profiles with legacy conversion, rear-touch mode, keyboard binding, mouse to right stick, stick feel
options, rear-lr slot fix, side-by-side installer (`VITALINK_DEST`).
**v0.6 (proposed):** profile list (new/duplicate/rename/delete) inside the mapper; restore-defaults button;
stick swap/invert toggles; per-stick deadzone/curve editor with a live plot; import/export a profile file;
front-screen custom tap points placed by touching the live picture.
**v0.7 (proposed, needs plugin work):** per-game auto-switch by Vita title ID. Needs a Vita-to-Deck
channel (an IN endpoint or a vendor control request in the plugin that returns the running title ID).
Layers/mode shifts, turbo, chords. Motion: needs a motion field in the packet and hooking `sceMotion` in
the plugin; vitacompanion has no motion API today (verified: no motion, accelerometer or gyro code anywhere in its 1.11 source).

## 11. Risks
- Mapping mistakes lock someone out: mitigated by the fixed View+Menu escape, View-tap Select, `MAPPING=off`,
  and nothing being sent while the mapper is open.
- A third-party font missing on SteamOS: falls back to the bitmap font (tested by code path, not on a Deck).
- Hotkey collisions: View + D-pad Up/Left are new hotkeys; those Deck controls are now held back while View
  is down (they were forwarded before).
- Rendering cost: the mapper draws ~100 primitives per frame with SDL2_gfx; the game video is paused into a
  dimmed thumbnail. Not measured on the Deck.

## 12. Test plan
Automated (all passing, headless on the build box): `deck/tests/test_mapping_v05.py` (83 checks: stick
conversion incl. a verbatim 0.4.4 comparison, legacy round trips, JSON validation, editor undo/redo, file
fallback, rear slots, the app's real `build_desired` with a fake pad, rear-touch mode, swapped sticks,
keyboard, mouse stick, and mapper flows: capture, arming, timeout, cancel, locked Select, flip, option,
save/close, escape), `deck/tests/test_controls_v04.py` (unchanged, passing), headless app runs with the
dummy video driver, and the side-by-side installer in a throwaway home.
On hardware (not done): open/close the mapper in Game Mode and Desktop Mode; bind with every Deck control
incl. back grips; check the live stick readout reaches 0/255 in all four directions; LBP layer change with
`ANTI_DEADZONE` 0 vs 0.2; rear-touch mode in a game that uses the rear pad; trackpad/mouse right-stick feel;
font rendering on SteamOS; frame rate with the mapper open.
