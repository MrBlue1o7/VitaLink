#!/usr/bin/env bash
# Installs Vita Link into ~/VitaLink for the current user. No root, no pacman, no system changes.
set -e
SRC="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
DEST="${VITALINK_DEST:-$HOME/VitaLink}"   # v0.5: VITALINK_DEST=~/VitaLink-next installs a side-by-side copy
echo "== Vita Link installer (v0.5.0-dev)"
command -v python3 >/dev/null || { echo "python3 not found (SteamOS ships it; is this SteamOS?)"; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3, 8)' || { echo "python3 is too old"; exit 1; }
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
# v0.5.3: Mirror is a mode inside Vita Link (View+R1), no separate menu entry any more.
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
echo "Installed to $DEST and added '$LABEL' to the app menu (Mirror: View+R1 inside Vita Link)."
echo "== Checks"
python3 -c "import sys; sys.path.insert(0, '$DEST/vendor'); import warnings; warnings.filterwarnings('ignore'); import sdl2; v=sdl2.SDL_version(); sdl2.SDL_GetVersion(v); print('SDL', v.major, v.minor, v.patch, 'OK')"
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
python3 -c "import sys; sys.path.insert(0, '$DEST'); import vitalink_usbinput as u, usb; print('pyusb', usb.__version__, 'OK; libusb:', u.find_libusb() or 'NOT FOUND (USB controls off, Wi-Fi still works)')"
python3 "$DEST/vitalink_usbinput.py" "$DEST/vitalink_videobench.py" probe-quiet 2>/dev/null || true
python3 "$DEST/vitalink_app.py" --print-map || true
echo
echo "Next (first install only): open Steam > Games > Add a Non-Steam Game to My Library > tick 'Vita Link' > Add Selected Programs."
