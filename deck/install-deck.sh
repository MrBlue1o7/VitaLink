#!/usr/bin/env bash
# Installs Vita Link into ~/VitaLink for the current user. No root, no pacman, no system changes.
set -e
SRC="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
DEST="$HOME/VitaLink"
echo "== Vita Link installer"
command -v python3 >/dev/null || { echo "python3 not found (SteamOS ships it; is this SteamOS?)"; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3, 8)' || { echo "python3 is too old"; exit 1; }
if [ "$SRC" != "$DEST" ]; then
  mkdir -p "$DEST"
  [ -f "$DEST/vitalink.conf" ] && cp "$DEST/vitalink.conf" /tmp/vitalink.conf.keep
  cp -r "$SRC"/. "$DEST"/
  [ -f /tmp/vitalink.conf.keep ] && mv /tmp/vitalink.conf.keep "$DEST/vitalink.conf"
fi
chmod +x "$DEST/run-vitalink.sh" "$DEST/install-deck.sh" "$DEST/vitalink_app.py"
mkdir -p "$HOME/.local/share/applications"
sed "s|@DEST@|$DEST|g" "$DEST/vitalink.desktop.in" > "$HOME/.local/share/applications/vitalink.desktop"
chmod +x "$HOME/.local/share/applications/vitalink.desktop"
echo "Installed to $DEST and added 'Vita Link' to the app menu."
echo "== Checks"
python3 -c "import sys; sys.path.insert(0, '$DEST/vendor'); import warnings; warnings.filterwarnings('ignore'); import sdl2; v=sdl2.SDL_version(); sdl2.SDL_GetVersion(v); print('SDL', v.major, v.minor, v.patch, 'OK')"
found=""
for d in /sys/class/video4linux/video*; do grep -qi psvita "$d/name" 2>/dev/null && found="/dev/$(basename "$d")" && break; done
[ -n "$found" ] && echo "Vita video: $found" || echo "Vita video: not plugged in right now (fine; plug it in before launching)"
. "$DEST/vitalink.conf"
if exec 3<>"/dev/tcp/$VITA_IP/1338" 2>/dev/null; then echo version >&3; read -t 3 -r reply <&3 || true; exec 3>&-; echo "Vita commands: ${reply:-no reply}";
else echo "Vita commands: cannot reach $VITA_IP:1338 (is the Vita on and on Wi-Fi?)"; fi
echo
echo "Next: open Steam > Games > Add a Non-Steam Game to My Library > tick 'Vita Link' > Add Selected Programs."
