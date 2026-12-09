# Vita Link: long-term product roadmap

## Direction

Vita Link already proves the core experience: live Vita video and audio on the
Deck, wired controls with a Wi-Fi fallback, remapping, touch, stick-feel options,
a status overlay, a portable Deck installer and an increasingly capable visual
mapper. The next constraint is not a shortage of features. It is confidence:
people need a safe way to install the Vita plugin, clear proof of what works on
which hardware, and diagnostics that turn failures into actionable reports.

Recommended order: **measure and automate first; make Vita installation safer;
then widen hardware and operating-system support; build ecosystem features only
after the protocol and support model are stable.** The user's #4 and #7 are the
right themes. I would start the benchmark baseline and CI immediately, then
release an installer only after its recovery behavior has been proven on-device.

## What already exists (so the roadmap builds on it)

| Area | Current state in the repositories | Remaining gap |
|---|---|---|
| Deck install | `deck/install-deck.sh` installs per-user without root, preserves `vitalink.conf`, and probes dependencies. `deck/package.sh` makes a portable x86-64 archive. | The user still extracts an archive, runs a shell script, adds a Steam shortcut and follows separate manual Vita steps. |
| Vita install | README instructions copy a `.skprx`, edit `ur0:tai/config.txt`, remove conflicting USB plugins and reboot. A recovery path (hold L at boot) is documented. | No guided Vita-side installer or safe automated config migration. This is the riskiest install step because the plugin runs in kernel space. |
| Controls | The in-development 0.5 work already has a visual mapper, saved JSON profiles, rear-touch mode, keyboard/mouse mapping, and `ANTI_DEADZONE` / `STICK_OUTER`. Headless tests cover stick conversion and the mapping path. | Per-stick response curves, profile management polish and sharing are future work; do not describe basic deadzone tuning as absent. |
| Protocol | A v1 packet spec exists in `docs/protocol.md`; the plugin has a matching C definition. The current interface carries Deck-to-Vita state only. | No cross-repository conformance suite or capability/readback path; the host cannot confirm the plugin's runtime ABI or applied input state over USB. |
| Compatibility | The Deck README lists untested Vita models, Steam Deck OLED, SteamOS versions and hubs. The plugin repository separately has a detailed firmware-module compatibility matrix. | Firmware binary compatibility is not the same as runtime testing on each Vita model, host, hub and cable. Publish those as separate evidence. |
| Performance | The README explains the calculated USB video rates, has a video benchmark tool and describes how to measure video latency, USB input latency and battery use. The app overlay already reports frame and gap statistics. | Several headline measurements are still explicitly “not yet measured”; there is not yet a reproducible public results set or rig. |
| Tests and releases | Both sides have useful automated tests and the plugin has extensive host-side tests. Recent VitaLink work is marked 0.5.0-dev. | Neither repository has a GitHub Actions workflow in the checked-out tree. README/install/changelog version references also need a release-time consistency pass. |
| Host operating systems | The host uses SDL2 and a portable Python app, but its video path is Linux V4L2 (`fcntl`/`mmap`), audio routing uses PipeWire's PulseAudio interface (`pactl`), and the release archive targets x86-64 Linux. | Windows and macOS need real video/audio backends and USB-access testing; UVC/UAC standards alone do not port those OS-specific pieces. |

## Roadmap phases

### Phase 0 — Establish a trustworthy baseline

1. **Publish a benchmark baseline, not just a benchmark recipe.** Use the existing
   `deck/vitalink_videobench.py` and overlay where possible. Record app and plugin
   versions/hashes, Vita model and firmware, host model/OS, hub/cable/port,
   selected video mode, ambient conditions for battery tests, and exact steps.
2. Separate values into **calculated**, **measured on one setup**, and
   **reproduced on multiple setups**. Do not turn a single 51 FPS overlay reading
   or a firmware ELF check into a universal performance/compatibility claim.
3. Start CI in both repositories. On VitaLink, run the headless controls/mapping
   tests and packaging/config-preservation checks with SDL's dummy video driver.
   On the plugin, run the existing host `make test` suite and a supported VitaSDK
   build if a reproducible toolchain setup is available. Keep licensed firmware
   images out of CI; synthetic fixtures can test the firmware selector's reject
   paths, while the external firmware matrix remains a separately reproducible
   local check.
4. Add protocol golden-packet tests across the host encoder and plugin parser:
   neutral, buttons, both sticks, touch, display, keepalive, malformed length,
   unknown flags and reserved bytes. The spec should define both required sender
   behavior and what older receivers accept. Keep the wire format backward
   compatible unless a capability/version handshake is added.
5. Before announcing 0.5, align the displayed app version, README, install guide,
   changelog and release artifact; the checked-out tree contains both 0.4.4
   install text and 0.5.0-dev code/docs.

**Exit gate:** a clean CI run, an installable release with matching version
strings, and one published Deck/Vita benchmark record with raw measurements.

### Phase 1 — Make installation safe and simple

The Deck already has a no-root, per-user install script. Improve that path with a
clear download-and-launch experience, explicit update/rollback instructions and
an installer self-check before pursuing a Decky rewrite. Keep the current
portable install as the recovery-friendly path; do not require a root package
manager or alter SteamOS system files.

For the Vita, treat “one click” as a safety project, not merely packaging a VPK.
A VPK can provide a guided installer UI, but first validate on real devices that
it can safely deploy the kernel plugin and modify the taiHEN configuration as
intended. The installer should:

- identify the exact firmware and model, show whether that firmware is in the
  plugin's verified support set, and distinguish that from hardware-tested
  status;
- detect `vitastream`, `udcd_uvc` and existing Vita Link entries, then explain
  conflicts and ask before changing anything;
- preserve the complete original config byte-for-byte in a verified backup,
  make only an idempotent, clearly marked change, and show the diff before the
  user confirms;
- install the plugin to the expected location, validate file size/hash, and
  never delete the previous working plugin automatically;
- offer a one-action rollback and repeat the documented “hold L to skip plugins”
  recovery steps before rebooting;
- check for vitacompanion and report the required version/ABI without silently
  claiming that a present file means its kernel export is active.

Start with a **read-only checker and config preview**, then test backup/restore on
throwaway config files, then a guided VPK prototype, then a small opt-in hardware
beta. Keep manual installation documented until the VPK is proven on Vita 1000,
Slim and PS TV separately. Avoid auto-installing or replacing vitacompanion: it
is a separate project with its own lifecycle and support obligations.

**Exit gate:** repeated install, upgrade, interrupted-install and rollback tests
on representative consoles, with no lost config lines and a documented recovery
path. A “one-click” label is earned only after those tests.

### Phase 2 — Compatibility matrix and support diagnostics

Turn the README's “tested / not yet tested” table into a living, evidence-backed
matrix. Each report should identify Vita model, firmware/CFW, plugin build,
VitaLink build, host model and OS, hub/cable/port, video/audio/control result,
replug result and any limitations. Link a short test recipe and label reports as
**community-reported**, **maintainer-reproduced**, or **automatically verified**.
Do not merge this with the plugin's static firmware-module matrix: one proves
code identity/import compatibility; the other proves real-device behavior.

Build a host-side “Why isn't it working?” screen from the probes the app already
has: Vita USB device found, UVC node present, vendor interface present, libusb
available, permission denied/busy, controls transport, audio source, plugin
`bcdDevice`, frame arrival and last error. Give each result a repair step and a
copyable support report that redacts IP addresses and user paths by default.

There is an important limit: current USB is one-way for input. The Deck can
identify USB/interface failures and inspect the advertised device version, but
it cannot prove that the Vita resolved vitacompanion ABI 3 or that an input was
applied. If that distinction becomes important, add a small, versioned vendor
control-plane readback to the plugin (capabilities and counters) before
promising ABI-level diagnostics. Keep that separate from the current input
endpoint and gate it by capability detection.

**Exit gate:** a user can distinguish “no device”, “wrong plugin”, “permission
or busy interface”, “video absent”, “audio absent” and “input backend unavailable”
without opening a terminal; the report gives maintainers reproducible setup data
without leaking private information.

### Phase 3 — Expand tested devices, then host platforms

**First: test hardware the existing app should already support.** Steam Deck OLED
and Vita 1000/PS TV are compatibility experiments, not separate client ports.
Test exact USB enumeration, video, audio, control, touch mapping, hot-unplug and
replug, and record model/firmware and hub/cable. For PS TV, explicitly test its
lack of built-in touch panels and whether the current touch-to-control mapping is
useful with the PS TV touch pointer; do not assume a screen stream alone makes
that control experience equivalent.

**Next: desktop Linux.** This reuses the current V4L2, SDL2, PyUSB/libusb and
PulseAudio-compatible routing model. Add device selection and distribution
instructions across common distros, and test permissions rather than assuming
SteamOS's `uaccess` behavior. This is the lowest-cost new audience.

**Then: Windows and macOS as deliberate backends.** Introduce small interfaces
for video capture, audio routing, controller input and USB vendor input while
keeping the Vita packet codec and state mapping platform-independent. Windows
needs Media Foundation (or an equivalent supported capture layer), WASAPI, and a
careful driver plan so libusb access to the vendor interface does not replace the
OS's UVC/UAC drivers for the composite device. macOS needs AVFoundation and
CoreAudio, plus macOS-specific interface claiming/permission tests. SDL2 helps
with rendering/gamepad input; it does not supply these complete capture and audio
routing paths automatically.

ROG Ally and Legion Go are good Windows pilot targets once the Windows backend
exists. Android with USB-OTG is a separate native-client project: USB host-mode,
UVC camera access, UAC routing and vendor-interface access vary by device and
Android version. Validate one representative handset and hub before promising
broad Android support. Keep the kernel plugin and packet protocol common across
all hosts.

**Exit gate per platform:** enumerate, stream video and audio, send controls,
recover from unplug/replug, install without privileged system changes, and pass
the same protocol conformance tests. Publish the specific tested OS/device list.

### Phase 4 — Profiles and an extension ecosystem

The v0.5 profile model already has room for title metadata, but the app cannot
currently know which Vita game is running: the plugin sends no title ID or other
state back. Build user-managed profile selection first (create, duplicate,
rename, import/export, restore defaults), then a community catalogue of small,
versioned mapping/profile data. A database should store only configuration and
known-issue metadata—not game images, copyrighted assets or save data—and should
have schema validation, attribution, moderation and a clear way to report bad
profiles.

Automatic per-game switching requires a trusted Vita-to-Deck signal. Prototype a
read-only title-ID/capability query over the vendor control plane; ensure it
cannot interfere with video/audio endpoints. Make auto-switch opt-in, show the
active profile, and retain a safe default when a title is unknown.

Do not ship a general-purpose plugin API yet. First extract stable app seams and
identify real add-on use cases. A future extension boundary should let add-ons
consume documented frames/events or contribute overlays/mapping transforms while
the core retains ownership of USB handles, audio routing and recovery. Prefer
versioned, data-driven profiles or a restricted extension interface over arbitrary
code that can stall the render loop or leave the Vita input held. Upscalers and
recorders should be separate opt-in consumers with measured CPU/latency costs;
they must not silently add a frame copy to the low-latency path.

### Phase 5 — Bidirectional features, only where the transport fits

The current vendor interface has a 64-byte **OUT** endpoint (Deck → Vita) and no
input return endpoint. It cannot carry clipboard, files or saves back to the Deck
as-is. A small EP0 control plane is suitable for capabilities, counters, title
ID, config and short status messages. It is not a good bulk file-transfer
protocol. Large transfers need a separately tested IN endpoint or a different
transport; endpoint/descriptor changes must be proven on Vita firmware and must
not disturb the UVC/UAC streams.

For any clipboard or save-sync feature, define explicit user consent, a narrow
allowlist of Vita paths, maximum transfer sizes, integrity checks, atomic writes,
conflict handling, backups and interruption recovery. Do not expose unrestricted
filesystem access through the kernel plugin. If the existing Wi-Fi/vitacompanion
route is adequate for larger files, compare its reliability and security before
adding USB endpoints.

## Distribution and community

- **Flatpak:** revisit when desktop Linux is a supported target. It can improve
  update/discovery, but the app needs camera, audio and composite USB access; test
  the sandbox permission model before promising that it “just works” on SteamOS.
- **Decky:** keep it optional and narrow. The existing in-app SDL mapper is built
  for Game Mode and controller-first use; a Decky plugin could later provide a
  one-tap profile switcher or status shortcut, but should not become a second
  owner of video/audio/USB sessions or a prerequisite for Vita Link.
- **Updates:** start with release notifications and verified downloads, not silent
  self-modifying updates. Preserve the current user config and provide rollback.
- **Community:** publish a short demo showing the single-cable setup, gameplay,
  controls/touch and known limitations. Use GitHub Discussions or a clearly
  linked support channel first; the project already has `CONTRIBUTING.md` and a
  detailed bug-report form. A channel is valuable only if someone can moderate
  it and convert reports into maintained compatibility data.

Stars are a lagging discovery signal, not a product milestone. Measure successful
first installs, time-to-first-picture, support issues per install, tested setup
coverage, and repeat use. A clear demo, searchable setup guide and a trustworthy
compatibility/benchmark page are more actionable growth work than adding social
features for their own sake.

## Recommended first three deliverables

1. **Baseline and CI:** add workflows for the existing host and plugin tests;
   publish an honest benchmark card with one fully described setup and raw data;
   add cross-repository protocol golden vectors.
2. **Vita installer prototype:** read-only checker + config diff/backup/rollback
   design first, then a guided VPK only after the install and recovery path is
   demonstrated on real hardware.
3. **Compatibility and diagnostic page:** collect controlled reports for Steam
   Deck LCD/OLED and Vita 1000/Slim/PS TV; distinguish runtime results from
   static firmware validation; turn existing USB/audio/video probe results into
   actionable steps.

Then choose the next host based on real demand and a successful Linux-desktop
prototype. Keep extensions, automatic per-game profiles and bulk bidirectional
sync behind the more fundamental milestones above.

## Status after the first pass

| Deliverable | State |
|---|---|
| CI in both repositories | **done.** `.github/workflows/ci.yml` in each: the plugin runs its host suite plus the input, protocol and installer tests; the app runs the controls, mapping, doctor and protocol tests, a sandboxed installer run, and builds the release archive. |
| Cross-repository protocol vectors | **done.** `tests/protocol-vectors.json` in the plugin repository is the one definition; the plugin's C test and the app's Python test both consume it, so encoder and parser cannot drift. The vectors also pin what v1 receivers ignore (`length`, reserved bytes, unknown flags). |
| Benchmark card | **started, honest baseline.** `docs/benchmarks.md` gives the reference rig, labels every number calculated / measured on one setup / reproduced, and includes a contribution template. Per-mode Deck runs are still missing. |
| Compatibility matrix | **started.** `docs/compatibility.md` defines evidence levels and the six-step test recipe, and a dedicated issue form collects the rig. Rows still need real hardware testing. |
| "Why isn't it working?" | **done for the host side.** `deck/vitalink_doctor.py`, `--doctor`, `--doctor-report`, and Select + D-pad Right in the app. It states plainly what it cannot prove, because USB input is one-way. |
| Vita installer | **safety core done and tested.** `src/tai_config.c` inspects, plans, diffs, edits byte-for-byte, verifies and checksums `config.txt`; `docs/vita-installer.md` is the VPK design and the on-device test plan. No VPK yet, no device trials. |
| Version alignment | **done for 0.5.0.** The app, installer banner, install guide, README, changelog and archive name all say 0.5.0 (the tag must match `VERSION`; the release workflow checks it). |
| Desktop Linux | still a port rather than a test: needs a camera/audio/permission pass on a real distribution. |
| Windows, macOS, Android | unchanged; each needs new capture and audio backends, not a packaging step. |
| Extension API, profile catalogue, automatic per-game switching, bidirectional sync | unchanged; all still depend on a Vita-to-host readback path that does not exist yet. |

The three recommended deliverables from above are therefore one done, one
started and one done-at-the-core: CI and vectors landed first because they are
what make every later change safe to accept.
