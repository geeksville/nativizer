#!/bin/bash
# Launch the REAL Eden Crafters through the real Steam chain, with the apitrace GLX wrapper
# interposed, so the host GL calls wine forwards end up in a trace file.
#
# Derived from tools/eden-sym-launch.sh (which is known to start the game on this device).
# Differences: LB_PRELOAD of apitrace glxtrace.so, TRACE_FILE, and no nativizer in front.
set -uo pipefail
ulimit -c unlimited

APPID=2570210
STEAM=/var/home/armada/.local/share/Steam
LIB=/run/media/armada/sd512/steamapps
GAME="$LIB/common/Eden Crafters"
COMPAT="$LIB/compatdata/$APPID"
SLR="$STEAM/steamapps/common/SteamLinuxRuntime_4-arm64"

APITRACE=""  # unused for the teardown run
TRACEDIR=/var/home/armada/eden-trace
rm -rf "$TRACEDIR"; mkdir -p "$TRACEDIR"

export HOME=/var/home/armada
export USER=armada LOGNAME=armada
export PATH=/usr/local/bin:/usr/bin
export LANG=C.UTF-8
export XDG_RUNTIME_DIR=/run/user/1000
export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
export DISPLAY=:1
export GAMESCOPE_WAYLAND_DISPLAY=gamescope-0

export SteamAppId=$APPID SteamGameId=$APPID SteamClientLaunch=1 SteamOverlayGameId=$APPID
export SteamOS=1 SteamTenfoot=1 SteamGamepadUI=1 SteamEnv=1
export STEAM_COMPAT_CLIENT_INSTALL_PATH=$STEAM
export STEAM_COMPAT_DATA_PATH=$COMPAT
export STEAM_COMPAT_APP_ID=$APPID
export STEAM_COMPAT_INSTALL_PATH="$GAME"
export STEAM_COMPAT_LIBRARY_PATHS="$STEAM/steamapps:$LIB"
export STEAM_COMPAT_TOOL_PATHS="$SLR:$LIB/common/SteamLinuxRuntime_sniper"
export STEAM_COMPAT_MOUNTS="$SLR:$LIB/common/SteamLinuxRuntime_sniper"
export STEAM_COMPAT_MACHINE_ARCHITECTURE=aarch64-linux-gnu
export STEAM_COMPAT_SHADER_PATH="$LIB/shadercache/$APPID"
export MESA_SHADER_CACHE_DIR="$LIB/shadercache/$APPID"
export MESA_SHADER_CACHE_MAX_SIZE=5G
export WINEDLLOVERRIDES=dxgi=n
export DXVK_HUD=none

# apitrace: preload the wrapper both as the host path and as the path the game mount
# namespace sees it under (a missing entry only warns).
# no apitrace preload for this run
export FD_FREE_LOG="$TRACEDIR/fd-teardown.log"
export ASAN_OPTIONS=detect_leaks=0:abort_on_error=1:quarantine_size_mb=256
export LD_PRELOAD="$HOME/mesa-asan/libasan.so.8"
:
export LD_LIBRARY_PATH="$HOME/mesa-asan:$HOME/mesa-teardown:/run/host$HOME/mesa-teardown:$GAME:$STEAM/linuxarm64"
unset JAVA_TOOL_OPTIONS || true

cd "$GAME" || { echo "eden-trace-launch: no game dir: $GAME" >&2; exit 1; }
: > "$GAME/edencraftersErrorLogs.txt"

echo "eden-inst-launch: FD_FREE_LOG=$FD_FREE_LOG"
exec /usr/libexec/armada/armada-game-launch \
  "$STEAM/linuxarm64/steam-launch-wrapper" --oom-score-adjust 900 -- \
  "$STEAM/steamrtarm64/reaper" SteamLaunch AppId=$APPID -- \
  "$SLR/_v2-entry-point" --verb=waitforexitandrun -- \
  "$STEAM/compatibilitytools.d/armada-proton/proton" waitforexitandrun \
  "$GAME/jre/bin/java.exe" -Xmx6G -Duser.language=en -Duser.country=US \
  -cp AlchemistPGjar com.badlogic.gdx.backends.lwjgl.DesktopLauncher
