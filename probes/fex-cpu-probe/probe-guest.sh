#!/bin/bash
# Run the deterministic CpuProbe under the SAME Proton/FEX x86-64 chain that the
# game uses (stock Steam command line from console_log.txt), but with the depot's
# Windows JVM instead of EdenCrafters.exe: no window, no clicks, no Steam API.
#
# Compare the SECTION/TOTAL lines against a native x86-64 JVM run of the same
# class file (probes/fex-cpu-probe/ref-x86-64.txt). Any difference is silent
# mis-emulation by FEX (or by JIT'd x86 code running under it).
set -uo pipefail

APPID=2570210
STEAM=/var/home/armada/.local/share/Steam
LIB=/run/media/armada/sd512/steamapps
GAME="$LIB/common/Eden Crafters"
COMPAT="$LIB/compatdata/$APPID"
NATIVIZER=/var/home/armada/nativizer/nativizer
PROBE_WIN='Z:/var/home/armada/eden-diag/probe'
if [ "$#" -gt 0 ]; then
  PROBE_ARGS=("$@")
else
  PROBE_ARGS=(-cp "$PROBE_WIN" CpuProbe)
fi

# --- Game Mode session plumbing ---------------------------------------------
export HOME=/var/home/armada
export USER=armada LOGNAME=armada
export PATH=/usr/local/bin:/usr/bin
export LANG=C.UTF-8
export XDG_RUNTIME_DIR=/run/user/1000
export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
export DISPLAY=:1

# --- The environment Steam exports for this app -----------------------------
export SteamAppId=$APPID SteamGameId=$APPID SteamClientLaunch=1 SteamOverlayGameId=$APPID
export STEAM_COMPAT_CLIENT_INSTALL_PATH=$STEAM
export STEAM_COMPAT_DATA_PATH=$COMPAT
export STEAM_COMPAT_APP_ID=$APPID
export STEAM_COMPAT_INSTALL_PATH="$GAME"
export STEAM_COMPAT_LIBRARY_PATHS="$STEAM/steamapps:$LIB"
export STEAM_COMPAT_TOOL_PATHS="$STEAM/steamapps/common/SteamLinuxRuntime_4-arm64:$LIB/common/SteamLinuxRuntime_sniper"
export STEAM_COMPAT_MOUNTS="$STEAM/steamapps/common/SteamLinuxRuntime_4-arm64:$LIB/common/SteamLinuxRuntime_sniper"
export STEAM_COMPAT_MACHINE_ARCHITECTURE=aarch64-linux-gnu
export LD_LIBRARY_PATH="$GAME:$STEAM/linuxarm64"

cd "$GAME" || { echo "probe-guest: no game dir: $GAME" >&2; exit 1; }

exec /usr/libexec/armada/armada-game-launch \
  "$NATIVIZER" --fex-debug --no-measure \
  "$STEAM/linuxarm64/steam-launch-wrapper" --oom-score-adjust 900 -- \
  "$STEAM/steamrtarm64/reaper" SteamLaunch AppId=$APPID -- \
  "$STEAM/steamapps/common/SteamLinuxRuntime_4-arm64/_v2-entry-point" --verb=waitforexitandrun -- \
  "$STEAM/compatibilitytools.d/armada-proton/proton" waitforexitandrun \
  "$GAME/jre/bin/java.exe" "${PROBE_ARGS[@]}"
