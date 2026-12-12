#!/usr/bin/env bash
# Installs Vita Link into ~/VitaLink for the current user.
# No root. This script never runs sudo, pacman, or apt.
# The same script is used on SteamOS and on other x86_64 Linux PCs (Linux Mint first).
# A missing program is explained in plain English. The copy still finishes.
set -e
SRC="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
DEST="${VITALINK_DEST:-$HOME/VitaLink}"   # v0.5: VITALINK_DEST=~/VitaLink-test installs a side-by-side copy
echo "== Vita Link installer (v0.6.0-dev)"

# Python is needed to run the app, not to copy the files.
PY_OK=0
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 was not found. Vita Link needs Python 3.8 or newer, so the app cannot start yet."
  echo "The files will still be copied. Install Python, then run this installer again."
  echo "  SteamOS: Python 3 comes with the system. On a Steam Deck, switch to Desktop Mode and try again."
  echo "  Linux Mint or Ubuntu: sudo apt install python3"
elif ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)'; then
  echo "Python 3 is too old ($(python3 -V 2>&1)). Vita Link needs Python 3.8 or newer."
  echo "The files will still be copied. Install a newer Python, then run this installer again."
  echo "  Linux Mint or Ubuntu: sudo apt install python3"
else
  PY_OK=1
fi
if [ "$SRC" != "$DEST" ]; then
  mkdir -p "$DEST"
  [ -f "$DEST/vitalink.conf" ] && cp "$DEST/vitalink.conf" /tmp/vitalink.conf.keep
  cp -r --remove-destination "$SRC"/. "$DEST"/   # unlink first: never rewrite files a running Vita Link has open/mapped
  [ -f /tmp/vitalink.conf.keep ] && mv /tmp/vitalink.conf.keep "$DEST/vitalink.conf"
fi
# Keep the user's settings, but add the new v0.2 settings section once (all defaults = no change).
if ! grep -q '^PROFILE=' "$DEST/vitalink.conf"; then
  { echo; sed -n '/^# ---- v0.2 controls/,$p' "$DEST/vitalink.conf.example"; } >> "$DEST/vitalink.conf"
  echo "Added the v0.2 settings section to vitalink.conf"
fi
if ! grep -q '^AUDIO=' "$DEST/vitalink.conf"; then
  { echo; sed -n '/^# ---- v0.3 audio/,/^AUDIO_LATENCY_MS=/p' "$DEST/vitalink.conf.example"; } >> "$DEST/vitalink.conf"
  echo "Added the v0.3 audio settings to vitalink.conf"
fi
if ! grep -q '^CONTROLS=' "$DEST/vitalink.conf"; then
  { echo; sed -n '/^# ---- v0.4 controls/,/^CONTROLS=/p' "$DEST/vitalink.conf.example"; } >> "$DEST/vitalink.conf"
  echo "Added the v0.4 controls setting to vitalink.conf"
fi
if ! grep -q '^TOUCHSCREEN=' "$DEST/vitalink.conf"; then
  { echo; sed -n '/^# ---- v0.5 controls/,$p' "$DEST/vitalink.conf.example"; } >> "$DEST/vitalink.conf"
fi
if ! grep -q '^VITA_SCREEN=' "$DEST/vitalink.conf"; then
  { echo; sed -n '/^# ---- v0.4.3 Vita screen/,/^VITA_SCREEN=/p' "$DEST/vitalink.conf.example"; } >> "$DEST/vitalink.conf"
  echo "Added the v0.4.3 Vita screen setting to vitalink.conf (VITA_SCREEN=auto)"
fi
chmod +x "$DEST/run-vitalink.sh" "$DEST/run-lsfg.sh" "$DEST/install-deck.sh" "$DEST/vitalink_app.py" "$DEST/vitalink_audio.py" "$DEST/vitalink_usbinput.py" "$DEST/vitalink_videobench.py" "$DEST/vitalink_mapping.py" "$DEST/vitalink_mapper.py" "$DEST/vitalink_mirror.py" "$DEST/vitalink_mirror_mode.py"
mkdir -p "$HOME/.local/share/applications"
if [ "$DEST" = "$HOME/VitaLink" ]; then
  DESKTOP="$HOME/.local/share/applications/vitalink.desktop"; LABEL="Vita Link"
else   # side-by-side copy: its own menu entry, never the main one
  DESKTOP="$HOME/.local/share/applications/vitalink-$(basename "$DEST").desktop"; LABEL="Vita Link ($(basename "$DEST"))"
fi
sed -e "s|@DEST@|$DEST|g" -e "s|^Name=Vita Link\$|Name=$LABEL|" "$DEST/vitalink.desktop.in" > "$DESKTOP"
chmod +x "$DESKTOP"
# v0.5: Mirror (experimental, off by default) is a mode inside Vita Link, no separate menu entry any more.
# Remove only the Mirror entry this copy created earlier (never another copy's).
if [ "$DEST" = "$HOME/VitaLink" ]; then
  OLD_MIRROR_DESKTOP="$HOME/.local/share/applications/vitalink-mirror.desktop"
else
  OLD_MIRROR_DESKTOP="$HOME/.local/share/applications/vitalink-mirror-$(basename "$DEST").desktop"
fi
if [ -f "$OLD_MIRROR_DESKTOP" ] && grep -q "$DEST/" "$OLD_MIRROR_DESKTOP"; then
  rm -f "$OLD_MIRROR_DESKTOP"; echo "Removed the old separate Mirror menu entry ($OLD_MIRROR_DESKTOP)"
fi
rm -f "$DEST/vitalink-mirror.desktop.in"
echo "Installed to $DEST and added '$LABEL' to the app menu."
echo "== Checks"
ARCH="$(uname -m 2>/dev/null || echo unknown)"
if [ "$ARCH" != "x86_64" ]; then
  echo "CPU: this computer is $ARCH. The release archive bundles SDL for x86_64. Other CPUs are unverified."
fi
if [ "$PY_OK" != 1 ]; then
  echo "SDL: skipped until Python 3.8 or newer is installed (see the note above)."
else
  if python3 -c "import sys; sys.path.insert(0, '$DEST/vendor'); import warnings; warnings.filterwarnings('ignore'); import sdl2; v=sdl2.SDL_version(); sdl2.SDL_GetVersion(v); print('SDL', v.major, v.minor, v.patch, 'OK')"; then
    :
  else
    echo "SDL: PySDL2 did not load, so the window cannot open yet."
    echo "Fix: a release archive already includes PySDL2 and SDL2 in vendor/. If you are running from a git checkout, install the same versions CI uses:"
    echo "  python3 -m pip install --user PySDL2==0.9.17 pysdl2-dll==2.32.10"
    echo "Linux Mint may also have a system package (not checked on a real Mint PC): sudo apt install python3-sdl2"
  fi
fi
found=""
for d in /sys/class/video4linux/video*; do grep -qiE "psvita|vitastream" "$d/name" 2>/dev/null && found="/dev/$(basename "$d")" && break; done
[ -n "$found" ] && echo "Vita video: $found" || echo "Vita video: not plugged in right now (fine; plug it in before launching)"
. "$DEST/vitalink.conf"
if [ -z "${VITA_IP:-}" ] || [ "$VITA_IP" = "192.168.1.100" ]; then
  echo "Vita commands (Wi-Fi): skipped, VITA_IP in $DEST/vitalink.conf is still the placeholder (only needed for Wi-Fi controls)"
else
  reply=$(timeout 5 bash -c 'exec 3<>"/dev/tcp/$0/1338" && echo version >&3 && read -t 3 -r r <&3 && echo "$r"' "$VITA_IP" 2>/dev/null || true)
  if [ -n "$reply" ]; then echo "Vita commands: $reply"; else echo "Vita commands: cannot reach $VITA_IP:1338 (is the Vita on and on Wi-Fi? only needed for Wi-Fi controls)"; fi
fi
echo
if [ "$PY_OK" != 1 ]; then
  echo "pyusb/libusb: skipped until Python 3.8 or newer is installed."
else
  python3 -c "import sys; sys.path.insert(0, '$DEST'); import vitalink_usbinput as u, usb; print('pyusb', usb.__version__, 'OK; libusb:', u.find_libusb() or 'NOT FOUND (USB controls off, Wi-Fi still works)')" \
    || echo "pyusb/libusb: the check could not run. USB controls need libusb. Linux Mint or Ubuntu: sudo apt install libusb-1.0-0   (Wi-Fi controls still work without it)."
  python3 "$DEST/vitalink_usbinput.py" "$DEST/vitalink_videobench.py" probe-quiet 2>/dev/null || true
  python3 "$DEST/vitalink_app.py" --print-map || true
fi
if ! command -v pactl >/dev/null 2>&1; then
  echo "Audio: pactl was not found, so the Vita's sound cannot be routed yet. Video and controls still work."
  echo "Fix (Linux Mint or Ubuntu, PulseAudio or PipeWire): sudo apt install pulseaudio-utils"
  echo "If the sound server is PipeWire it also needs its Pulse compatibility layer (often the package pipewire-pulse). Not checked on a real Mint PC."
fi
echo
# Same ID=steamos test as run-vitalink.sh. VITALINK_OS_RELEASE is for tests only.
OSREL="${VITALINK_OS_RELEASE:-/etc/os-release}"
if grep -qi '^ID=steamos' "$OSREL" 2>/dev/null; then
  echo "Next (first install only): open Steam > Games > Add a Non-Steam Game to My Library > tick 'Vita Link' > Add Selected Programs."
else
  echo "Next: '$LABEL' is in your application menu. You can also start it with:"
  echo "  $DEST/run-vitalink.sh"
  echo "A Steam Deck is not required. The keyboard works, and a gamepad works once the system shows it to the app."
  echo "If a line above names a missing program, run the command it prints. This installer does not run sudo."
  echo "If the doctor later says the Vita's USB device is not allowed, the commands are in $DEST/INSTALL-LINUX.md."
fi
