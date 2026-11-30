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
exit "${PIPESTATUS[0]}"
