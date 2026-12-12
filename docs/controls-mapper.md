# Visual control mapper (v0.5)

The mapper lets a player see the Vita, pick an input and press the Deck control that should drive it.
Status: built in Vita Link 0.5.0 and covered by headless tests; not yet exercised on hardware in every
mode (see [Not verified](#not-verified)). **Built** means in the code and tested headless; **Proposed**
means not built.

![Mapper, front view](images/mapper/mapper-live.png)

The screenshot is from the headless renderer. The mapper labels the Deck's Select and Start buttons
"View" and "Menu"; this page and the README call them Select and Start, as the overlay does.

## How controls work

- Controls go **Deck to Vita only**: a 64-byte state packet on the plugin's vendor interface (see
  [protocol.md](protocol.md)), or text commands to vitacompanion over Wi-Fi. Nothing comes back, so the app
  cannot know which Vita game is running.
- The packet carries 17 button bits, two sticks (0-255, 128 centre), four front and four rear touch slots,
  and a backlight byte. It has no motion field.
- Deck controls are SDL gamepad buttons after Steam Input. L2 and R2 are digital. Select is a modifier for
  the hotkeys and is sent to the Vita as a tap when released without a combination.
- Three built-in profiles (`default`, `shooter`, `classic`) and `MAP_*` settings in `vitalink.conf` keep working
  unchanged. `--print-map` prints the mapping in effect.

## The mapper screen

Open it with **Select + D-pad Up** (F5 on a keyboard). Nothing is sent to the Vita while it is open.

- **Centre:** the Vita, front or rear view (schematic, not to scale). Each input carries a chip naming the Deck
  control that drives it; unmapped inputs pulse amber with "!". The front view shows the live game, dimmed,
  with a 3x3 grid of tap points; the rear view shows the four rear-touch quadrants and a locked
  "Motion: not yet" tile.
- **Top right:** a small Steam Deck outline. The control bound to the selected Vita input glows blue; anything
  pressed glows green.
- **Right panel:** the selected input, what drives it, conflicts, hotkey notes, the exact stick values sent
  (for example "X 128 Y 255"), and the list of unmapped inputs.
- **Bottom left:** the other side of the Vita, small; tap it or press Y to flip.
- **Controls:** D-pad or left stick moves focus, A binds (press the Deck control within 5 seconds), X clears,
  Y flips front/rear, L1 undo, R1 redo, Menu saves, B goes back (asks once if unsaved). Mouse or touch: tap
  an input. Keyboard: arrows, Enter, Del, Tab, Ctrl+Z/Y/S, Esc.
- **Escape:** holding Select + Start for 1.5 seconds quits Vita Link from anywhere, including the mapper. It
  reads the raw Deck buttons, so no mapping can remove it.

| | |
|---|---|
| ![](images/mapper/mapper-front.png) | ![](images/mapper/mapper-rear-unmapped.png) |
| ![](images/mapper/mapper-capture.png) | ![](images/mapper/mapper-rear-touchscreen.png) |

The mapper is an in-app SDL2 screen, so it runs in the same window as the game in Game Mode and Desktop
Mode and needs no extra dependency. Text uses the system's sans font through fontconfig, with the app's
built-in bitmap font as a fallback.

## Profiles

Saved mappings are JSON files in `~/VitaLink/mappings/<name>.json`, written atomically with the previous file
kept as `.bak`; `.active-mapping` names the one in use. `MAPPING=off` in `vitalink.conf` ignores them, and
`--profile` on the command line does too. A broken or newer-version file falls back to `PROFILE`/`MAP_*` with
a message.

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

Keys are Vita inputs (what the picture shows) and values list the Deck sources: buttons (`A` to `PADDLE4`,
digital `LT`/`RT`), `LEFT_STICK`/`RIGHT_STICK`, and `KEY:<SDL name>`. `BACK` (Select) is reserved for hotkeys. Old
`MAP_*` settings convert both ways, and the app turns a saved profile back into the same spec the 0.4.x input
path used.

## Other 0.5 input options

- **Rear-touch mode:** `TOUCHSCREEN=front|rear`, `--touchscreen`, Select + D-pad Left (F6), or the mapper makes
  the Deck touchscreen drive the Vita's rear touchpad. Switching lifts all fingers first. The packet and
  plugin already carried rear slots, so no plugin change was needed. It is not yet confirmed whether the real
  rear panel reports a smaller coordinate range than the front.
- **Keyboard and mouse:** keys can be bound in the mapper; `MOUSE=right-stick` turns mouse or trackpad motion
  into the Vita right stick (`MOUSE_GAIN`, a starting value that has not been tuned on hardware).
- **Stick feel:** `ANTI_DEADZONE`, `STICK_OUTER` and `STICK_RANGE_CAP` (all off by default) for games whose own
  deadzone is large. A report that pushing the stick down does not register in LittleBigPlanet is parked; see
  the README's Known issues and the CHANGELOG for what was fixed and what is still open.
- **Rear-touch corners:** each corner has its own touch slot, so L3 and R3 can be held together.

## Not verified

Automated tests: `deck/tests/test_mapping_v05.py` covers stick conversion (including a comparison with the
0.4.4 values), legacy round trips, JSON validation, editor undo/redo, file fallback, rear slots, rear-touch
mode, keyboard, mouse-as-stick and the mapper flows. It needs PySDL2, so it is run by CI.

Not yet done on hardware: opening and closing the mapper in Game Mode and Desktop Mode, binding every Deck
control including the back grips, the live stick readout reaching 0 and 255 in all four directions, rear
touch in a game that uses the rear pad, trackpad-as-stick feel, font rendering on SteamOS and the frame rate
with the mapper open.

## Proposed

Layers (hold a button to shift), a profile list inside the mapper, restore-defaults, stick swap/invert,
per-stick curves, profile import/export and custom front tap points. Per-game switching by Vita title ID
would need a Vita-to-Deck channel in the plugin; motion would need a motion field in the packet and a
vitacompanion API that does not exist today.
