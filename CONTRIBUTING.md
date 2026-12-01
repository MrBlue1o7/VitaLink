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
