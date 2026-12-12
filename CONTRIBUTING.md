# Contributing

Thanks for taking an interest in Vita Link.

## Issues

Please file bugs and questions on this repository, using the bug-report
template when it fits. That form asks for the Vita model and firmware, the
plugin version, SteamOS version, and the hub or cable, plus an overlay
screenshot with any IP address hidden.

For something that is clearly only about the kernel plugin, you can also
open an issue on [vitastream-vitalink](https://github.com/MrBlue1o7/vitastream-vitalink).
If the app and the plugin are both involved, prefer this repo.

## Pull requests

- The Deck app (`deck/`, docs) is MIT. The plugin (`vita-plugin/`) is
  GPL-3.0, like upstream vitastream; keep that license on plugin changes.
- Do not force-push `main` or the plugin's `vitalink` branch.
- Do not commit logs, personal `vitalink.conf` values, IP addresses,
  credentials, or diagnostic dumps that contain them.

## Building

See the Building section of the [README](README.md). The plugin needs
VitaSDK; the Deck app is plain Python 3. `git clone --recursive` is
required if you need `vita-plugin/`.

## Tests

CI runs these (and more, see `.github/workflows/ci.yml`) on pushes to `main` and on pull requests; run them before sending a change.

```sh
python3 deck/tests/test_controls_v04.py       # USB/Wi-Fi handover, no overlap
python3 deck/tests/test_mapping_v05.py        # mapping model, mapper, stick conversion
python3 deck/tests/test_doctor.py             # diagnostics report
python3 deck/tests/test_protocol_vectors.py   # packet encoder against the shared vectors

# plugin tests, from the vita-plugin/ submodule (git clone --recursive):
cd vita-plugin
make -C tests test                            # plugin host tests
make -C tests test-vitalink-core              # input core + parser vectors, no VitaSDK
```

The protocol vectors (`vita-plugin/tests/protocol-vectors.json`) are the one
definition of the wire format: the plugin's parser test and the app's encoder
test both read them, so a change to the packet layout updates the JSON once, and
neither side can quietly drift. The packet layout and the rules for what a
receiver must ignore are in [docs/protocol.md](docs/protocol.md).

Not covered by CI, and stated as such in the docs: anything that needs a Vita, a
Deck, a hub or a firmware image. Those results go in the compatibility matrix,
not in a test.

## Reporting

`python3 deck/vitalink_app.py --doctor` prints a redacted report; attach it to a
bug report instead of a screenshot of the overlay. What it cannot prove, and why,
is in [docs/diagnostics.md](docs/diagnostics.md).
