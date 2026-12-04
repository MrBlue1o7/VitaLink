#!/usr/bin/env bash
# Vita Link frame-generation launcher (Decky LSFG-VK / lsfg-vk).
#
# Steam launch option for the Vita Link shortcut (type exactly this, nothing else):
#     /home/deck/VitaLink-next/run-lsfg.sh %command%
#
# lsfg-vk only sees Vulkan swapchains and Vita Link draws with OpenGL, so this wrapper runs Vita Link's
# OpenGL through Zink (OpenGL on Vulkan), then hands over to the Decky plugin's ~/lsfg script (which
# selects the plugin's profile and applies its settings) with the original command.
#
# Settings (vitalink.conf, or the same name in the environment, which wins). All optional:
#   LSFG_ZINK=1          1 = run Vita Link's OpenGL through Zink (needed for frame generation); 0 = off
#   LSFG_KOPPER_DRI2=1   1 = LIBGL_KOPPER_DRI2=1, the usual Zink-under-Xwayland/gamescope workaround
#   LSFG_FPS=30          video rate asked of the Vita while frame generation is on: 30, 60 or off
#                        (30 + 2x frame generation = 60 on the Deck's 60 Hz screen; off = keep your last Select+B mode)
#   LSFG_LAUNCHER=       the Decky script to run (default ~/lsfg)
# Multiplier, flow scale and the profile come from the Decky LSFG-VK plugin (~/.config/lsfg-vk/conf.toml).
# If the Decky script is missing, Vita Link still starts, as normal, without Zink or frame generation.
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
CONF="${VITALINK_CONF:-$HERE/vitalink.conf}"

# value of KEY: the environment first, then a KEY=value line in vitalink.conf (quotes stripped), then $2
setting() {
  local cur="${!1-}" line
  if [ -n "$cur" ]; then printf '%s' "$cur"; return; fi
  if [ -f "$CONF" ]; then
    line="$(sed -n "s/^[[:space:]]*$1=//p" "$CONF" | tail -n 1)"
    line="${line%%#*}"; line="${line//\"/}"; line="${line//\'/}"; line="${line//[[:space:]]/}"
    if [ -n "$line" ]; then printf '%s' "$line"; return; fi
  fi
  printf '%s' "$2"
}
on() { case "$(setting "$1" "$2")" in 0|off|no|false|OFF|No|NO|False|FALSE) return 1 ;; *) return 0 ;; esac; }

if [ "$#" -eq 0 ]; then
  echo "usage: run-lsfg.sh COMMAND [ARGS...]   (Steam launch option: $HERE/run-lsfg.sh %command%)" >&2
  exit 2
fi

LAUNCHER="$(setting LSFG_LAUNCHER "$HOME/lsfg")"
if [ ! -x "$LAUNCHER" ]; then
  echo "run-lsfg: $LAUNCHER not found or not executable (Decky LSFG-VK not set up?): starting without frame generation" >&2
  exec "$@"
fi

export VITALINK_LSFG=1
if on LSFG_ZINK 1; then
  export MESA_LOADER_DRIVER_OVERRIDE=zink GALLIUM_DRIVER=zink
  if on LSFG_KOPPER_DRI2 1; then export LIBGL_KOPPER_DRI2=1; fi
fi
FPS="$(setting LSFG_FPS 30)"
case "$FPS" in
  30|60) export VITALINK_FPS="$FPS" ;;
esac
exec "$LAUNCHER" "$@"
