# Compatibility matrix

Two different questions get confused in bug reports, so they are answered in two
different places:

- **Can this firmware run the plugin at all?** That is static compatibility:
  module identity, imports and code context. The plugin repository answers it
  with `docs/firmware-compatibility.md`, derived from firmware images, offline.
- **Does it actually work here, end to end?** That is runtime compatibility, and
  it is what this page collects: real consoles, real hosts, real hubs and cables,
  with the exact behaviour observed.

A firmware being in the static matrix does not mean anyone has plugged it in.

## Evidence levels

Every row is labelled:

| Level | Meaning |
|---|---|
| **verified** | produced by the automated tests in CI (no hardware involved) |
| **maintainer-reproduced** | the maintainer ran the recipe below on that hardware |
| **community-reported** | someone reported the result with enough detail to reproduce it, and nobody has contradicted it |
| **open** | not tested, or tested with an unresolved difference |

## Current matrix

| Vita | Firmware | Host | Result | Level |
|---|---|---|---|---|
| Slim (PCH-2000) | 3.60, Ensō + taiHEN | Steam Deck LCD, SteamOS 3.9.5, USB-C hub | video, audio, USB controls, Wi-Fi fallback, front/rear touch all work | maintainer-reproduced |
| Slim (PCH-2000) | 3.60 | Mac (upstream vitastream video ceiling work) | upstream measurement: video 52-57 FPS at 960x544 depending on port; no Vita Link input layer; not reproduced on a Deck | open |
| Vita 1000 (OLED) | any | any | not tested | open |
| PS TV | any | any | not tested; note it has no touch panels, so touch-derived mappings need their own result | open |
| Slim, 1000 | 3.61-3.74 | any | static matrix covers some of these; no runtime reports | open |
| Slim (PCH-2000) | 3.60 | Steam Deck OLED | not tested | open |
| Slim (PCH-2000) | 3.60 | desktop Linux, other distros | not tested; the app needs V4L2, SDL2, libusb and PipeWire's pulse layer | open |
| any | any | Windows, macOS | not supported: the video and audio paths are Linux-specific | open |

Regenerate the parts that can be checked without hardware with (the two `make` lines run from `vita-plugin/`, the rest from the repository root):

```sh
make -C tests test                     # plugin: video, audio, USB, config, installer
make -C tests test-vitalink            # plugin: input core, protocol vectors, descriptors
python3 deck/tests/test_protocol_vectors.py   # app: encoder against the same vectors
python3 deck/tests/test_controls_v04.py       # app: USB/Wi-Fi handover
python3 deck/tests/test_mapping_v05.py        # app: mapping, mapper, stick conversion
python3 deck/tests/test_doctor.py             # app: diagnostics
```

## Test recipe

A report is only useful if the next person can repeat it. Six things in order:

1. **Setup.** Vita model, firmware and CFW, plugin release and SHA-256,
   vitacompanion version, Vita Link version, host model and OS version, hub model
   and cable type, and whether the link is direct or through a hub.
2. **Doctor.** `python3 ~/VitaLink/vitalink_app.py --doctor` (redacted already).
   It shows whether the Vita enumerates, whether the input interface exists, the
   advertised `bcdDevice`, the video node and the audio source.
3. **Video.** `python3 ~/VitaLink/vitalink_videobench.py --seconds 10`, all modes.
4. **Audio.** Sound through the Deck while the app runs, silence after it quits,
   no duplicate playback from a leftover loopback module.
5. **Controls.** Buttons, both sticks, front touch (Deck touchscreen), rear touch
   (triggers and stick clicks), and the Select combinations. Then the Wi-Fi
   fallback with `CONTROLS=wifi`.
6. **Recovery.** Unplug mid-game, replug, and check that video resumes, audio
   comes back, and nothing stays pressed. Do it twice: once slowly, once quickly,
   because the known audio issue only appears after quick replugs.

Record failures with the overlay visible (Select + Y) and note whether the Vita's
own panel was on.

## Reporting

Open a compatibility report with the issue form: it asks for exactly the fields
above. Reports without a rig description are moved to "open" until one arrives,
because that is what the label means.

Rules for this page:

- No row is promoted to **maintainer-reproduced** without the recipe above.
- A result that differs between two identical-looking setups is listed as a
  separate row, with the difference named (hub, cable, port).
- Static firmware coverage stays in the plugin repository; it is never merged
  into this table.
