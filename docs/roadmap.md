# Vita Link roadmap

## Direction

Vita Link already provides live Vita video and audio on the Deck, wired controls with a Wi-Fi fallback,
remapping, touch, stick-feel options, a status overlay, a per-user Deck installer and a visual mapper. The next
constraint is confidence rather than features: people need a safe way to install the Vita plugin, clear
evidence of what works on which hardware, and diagnostics that turn failures into actionable reports.

The planned order is: measure and automate first; make Vita installation safer; widen hardware and
operating-system support; build ecosystem features only after the protocol and support model are stable.

## Where things stand (v0.5.0)

| Area | State | Remaining |
|---|---|---|
| Deck install | `deck/install-deck.sh` installs per user without root and keeps `vitalink.conf`; `deck/package.sh` builds a reproducible x86-64 archive. | The Vita-side steps are still manual. |
| Vita install | The README documents copying a `.skprx`, editing `ur0:tai/config.txt` and the hold-L recovery. The plugin repository has a tested, I/O-free checker and planner for `config.txt` and a design for a guided VPK. | No Vita-side installer yet, and no device trials of one. |
| Controls | Visual mapper, JSON profiles, rear-touch mode, keyboard and mouse mapping and stick-feel options ([controls-mapper.md](controls-mapper.md)). | Per-stick curves, profile management and sharing. |
| Protocol | [protocol.md](protocol.md) defines v1; shared test vectors in the plugin repository are used by both the plugin's C test and the app's Python test. | The link is one-way (Deck to Vita): no capability or readback path. |
| Compatibility | [compatibility.md](compatibility.md) defines evidence levels and a test recipe; one setup is recorded. | Rows need real hardware: Vita 1000, PS TV, Deck OLED, other hubs and cables. |
| Performance | [benchmarks.md](benchmarks.md) separates calculated and measured numbers; one per-mode Deck run exists (raw output not included). | USB control latency, video latency and battery are not yet measured. |
| Tests and CI | GitHub Actions runs the Deck tests, a sandboxed installer run and the archive build on pushes to `main` and on pull requests; a tag-triggered workflow drafts releases. | The release workflow has not run yet. |
| Diagnostics | The doctor (`--doctor`, Select + D-pad Right) reports what the host can prove ([diagnostics.md](diagnostics.md)). | See the readback item below. |
| Host platforms | Linux with V4L2, SDL2, libusb and PipeWire's pulse layer; the archive targets x86-64. | Windows, macOS and Android need new capture and audio backends. |

## Phases

**1. Trustworthy baseline.** Publish a benchmark baseline with raw output, not only a recipe: record app and
plugin versions, Vita model and firmware, host, hub and cable, video mode and exact steps. Keep numbers
labelled calculated, measured on one setup, or reproduced on several. Keep the wire format backward
compatible unless a version handshake is added.

**2. Safer Vita installation.** Start with a read-only checker and a config preview, then backup and restore
on throwaway files, then a guided VPK prototype, then a small opt-in hardware beta. The installer should
identify model and firmware, detect conflicting plugins and ask before changing anything, keep a verified
byte-for-byte backup, show a diff, never delete the previous plugin automatically, and offer a one-action
rollback. A "one-click" label is earned only after repeated install, upgrade, interrupted-install and
rollback tests on real consoles. It will not install or replace vitacompanion.

**3. Compatibility matrix and diagnostics.** Turn the compatibility table into an evidence-backed matrix, with
reports labelled community-reported, maintainer-reproduced or automatically verified. The Deck cannot prove
that the Vita applied an input; a small versioned vendor control-plane readback (capabilities and counters
over EP0) would close that gap, but it is designed, not implemented.

**4. More hardware, then more hosts.** First test hardware the app should already support (Steam Deck OLED,
Vita 1000, PS TV, other hubs). Then desktop Linux, then Windows and macOS as deliberate backends with their
own video capture, audio routing and USB-access work. Android over USB-OTG would be a separate client.

**5. Profiles and extensions.** User-managed profile selection first; automatic per-game switching needs a
Vita-to-Deck title-ID signal that does not exist yet. A community profile catalogue would hold only
configuration data. A general plugin API is deferred until real add-on use cases exist.

**6. Bidirectional features.** The current vendor interface has only an OUT endpoint, so clipboard, files or
saves would need a separately tested IN endpoint or another transport, plus explicit consent, path
allowlists, size limits and integrity checks.

## Distribution

- **Flatpak:** revisit when desktop Linux is a supported target; the sandbox permissions for camera, audio and
  composite USB need testing first.
- **Decky:** optional and narrow, for example a profile switcher; never a second owner of the video, audio or
  USB sessions and never a prerequisite.
- **Updates:** release notifications and verified downloads before any automatic update, with the user's
  config preserved and a rollback.
- **Community:** a short demo of the single-cable setup, a searchable setup guide, and the compatibility and
  benchmark pages are the priority; support goes through GitHub issues and the bug and compatibility forms.
