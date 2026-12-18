#!/bin/bash
# Control run: a Unity macOS game under the same machlator-dev, with the present brightness probe.
BIN=$HOME/.local/share/Steam/compatibilitytools.d/machlator-dev/machlator
d=$HOME/ctrl-thronefall
rm -rf "$d/data" "$d/run.log" "$d/done.txt"; mkdir -p "$d/data/logs"
APP="/run/media/armada/sd512/steamapps/common/Thronefall/thronefall.app"
env DISPLAY=:1 SteamAppId=2239150 SteamGameId=2239150 STEAM_COMPAT_APP_ID=2239150 \
    STEAM_COMPAT_CLIENT_INSTALL_PATH="$HOME/.local/share/Steam" \
    MESA_SHADER_CACHE_DIR="$d/shadercache" DISABLE_VELA_NPU=1 DISABLE_VELA_NPUSR=1 MACHLATOR_PERF_DIAG=1 \
    timeout -s TERM --kill-after 10 35 "$BIN" --data "$d/data" --log "$d/run.log" "$APP" > "$d/stdout.txt" 2>&1
echo "rc=$?" > "$d/done.txt"
