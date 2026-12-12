# Vita Link Mirror: setup and status

## Important status

**Mirror is not part of the v0.5.0 release.** It is experimental, **hidden by default** and **not validated on
real hardware**. There is no published mirror-capable `.skprx`: you must build the plugin yourself with
VitaSDK. The Deck app and plugin source exist, but endpoint switching, Vita display writes (the Mirror plugin
build writes into the framebuffer the foreground app owns), EP0 controller replies and sustained streaming
still need a real Vita test. Do not replace a working Vita plugin unless you are comfortable recovering with
VitaShell.

In the Deck app the feature is off unless `EXPERIMENTAL_MIRROR=1` is set in `~/VitaLink/vitalink.conf`.
With it off, Select + R1 (F9) shows "Mirror isn't in this release", the overlay has no Mirror hint, and
`START_MODE=mirror` is ignored. The flag only controls the in-app hotkey: the standalone script `vitalink_mirror.py` (below) is part of the archive and **bypasses the flag**, so running it directly starts the unvalidated Mirror path.

## Build the Deck package

Mirror's code is included in the normal Deck archive for developers (`deck/package.sh`, or a release's `vitalink-<version>-x86_64.tar.gz`), but it is not offered as a feature of this release.
To package it yourself on an x86_64 Linux computer or Steam Deck with Python 3, git and internet access:

```sh
git clone https://github.com/MrBlue1o7/VitaLink.git
cd VitaLink
./deck/package.sh
```

The output is `dist/vitalink-<version>-x86_64.tar.gz`. The package script downloads the pinned SDL Python/runtime
wheels and includes them with the app. Transfer the archive to the Deck if you built it elsewhere, then in
Desktop Mode, in Konsole:

```sh
tar xzf vitalink-<version>-x86_64.tar.gz
./VitaLink-<version>/install-deck.sh
```

This installs under `~/VitaLink` and preserves `vitalink.conf`. Nothing is installed system-wide by this step,
and there is no separate Mirror menu entry. Add `EXPERIMENTAL_MIRROR=1` to `vitalink.conf` to enable the
in-app hotkey.

## Build and install the Vita plugin

This requires a VitaSDK toolchain; the Steam Deck package does not include a Vita plugin binary. On a development computer with VitaSDK configured:

```sh
git clone --branch vitalink https://github.com/MrBlue1o7/vitastream-vitalink.git
cd vitastream-vitalink
make clean VIDEO_KERNEL_POOL=1 VITALINK_MIRROR=1
make vitastream.skprx VIDEO_KERNEL_POOL=1 VITALINK_MIRROR=1
```

The result is `vitastream.skprx`. Back up `ur0:tai/config.txt` and the currently installed plugin first. In VitaShell, copy the built file to `ur0:tai/vitastream_vitalink.skprx`. Under `*KERNEL` in `ur0:tai/config.txt`, load that file and disable any other `vitastream.skprx` or `udcd_uvc.skprx` entry; only one UVC plugin can own the device. Reboot the Vita. If a plugin change prevents booting, hold **L** while powering on to skip plugins, then restore the backup in VitaShell.

Do not use a normal release plugin for Mirror: the host requires device revision `0x0102`, which this opt-in build advertises.

## First connection test

1. Connect the Vita's micro-USB port to the Deck using a data-capable cable and any required USB-C adapter/hub.
2. Quit the regular **Vita Link** app (or use its Select + R1 hotkey with `EXPERIMENTAL_MIRROR=1`); it owns the same USB interface.
3. From Desktop Mode Konsole, run a short host-only pipeline check:

   ```sh
   python3 ~/VitaLink/vitalink_mirror.py --dry-run --headless --source test --duration 3
   ```

   This checks the Deck-side frame/protocol path only; it does not talk to the Vita.
4. To attempt the real USB test-pattern stream, run:

   ```sh
   python3 ~/VitaLink/vitalink_mirror.py --source test
   ```

   The app should report Vita and plugin status in its window. Press Escape to quit. If permissions prevent USB access, install the provided `70-vitalink-vitastream.rules` rule as described in `deck/INSTALL-DECK.md`, then unplug/reconnect the Vita. Real Deck-screen capture additionally needs an ffmpeg build with `kmsgrab` or `x11grab`; start with `--source test` to separate capture setup from the USB path.

The default app also attempts to create a `/dev/uinput` virtual gamepad. If the controls row reports that uinput is unavailable, the udev rule shown in [docs/mirror.md](mirror.md) is a system-level alternative; it requires administrator approval. You may use `--no-pad` to isolate video transport, but Vita controls will not reach the game.

## What is not verified

A green software test or the Deck's dry run does not establish that the Vita accepts the alternate USB setting or that its panel updates. The remaining hardware checks and expected failure symptoms are listed in [docs/mirror.md](mirror.md) in the host repository and in the plugin repository's `docs/mirror.md`. Start with a test-pattern frame, then verify panel output, sustained frame rate, controls, and recovery to the normal alternate setting. Until those checks pass on hardware, treat Mirror as a developer experiment rather than a supported install.