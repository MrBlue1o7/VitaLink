#!/usr/bin/env bash
# Vita Link launcher. Works from Steam (Game Mode or Desktop Mode), the app menu, or Konsole.
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
VITA_IP=192.168.1.100
VITALINK_ARGS=""
[ -f "$HERE/vitalink.conf" ] && . "$HERE/vitalink.conf"
ARGS=()
if grep -qi '^ID=steamos' /etc/os-release 2>/dev/null; then ARGS+=(--fullscreen); fi
export VITA_IP
python3 "$HERE/vitalink_app.py" "${ARGS[@]}" $VITALINK_ARGS "$@" 2>&1 | tee "$HERE/last-run.log"
rc="${PIPESTATUS[0]}"
# Crash-safe cleanup: the app removes .vita-screen-off when it puts the Vita screen back on. If the app died
# without doing that, turn the Vita screen on here (unless VITA_SCREEN=off) and put nosleep back.
if [ -f "$HERE/.vita-screen-off" ]; then
  vs_cmd() { timeout 3 bash -c 'exec 3<>"/dev/tcp/$0/1338" && printf "%s\n" "$1" >&3 && timeout 2 cat <&3' "$VITA_IP" "$1" 2>/dev/null; }
  if [ "${VITA_SCREEN:-auto}" != "off" ]; then vs_cmd "screen on" >/dev/null; fi
  grep -q '^nosleep_prev=off' "$HERE/.vita-screen-off" && vs_cmd "nosleep off" >/dev/null
  rm -f "$HERE/.vita-screen-off"
  echo "run-vitalink.sh: restored the Vita screen after an unclean exit" | tee -a "$HERE/last-run.log" >> "$HERE/vitalink.log"
fi
exit "$rc"
