#!/bin/bash
# Run Eden Crafters' stock Steam launch (Proton 11 ARM64 / FEX) with the
# **unfixed** GL stack, for crash-stack capture on the device.
#
# Identical to ~/nativizer/run-dut.sh except:
#   * no JAVA_TOOL_OPTIONS agent (keep the JVM as plain as possible),
#   * `--observe` instead of `--fex-debug` (no FEX/PROTON log churn that could
#     change timing), and
#   * the FEX/SMC debug knobs are left unset (stock behaviour),
#   * `ulimit -c unlimited`, so the whole process is dumped.
#
# The GL stack is whatever the system provides (Mesa 26.3.1, BuildID
# 4ccb520c…) - deliberately *not* ~/mesa-fix, which is the patched build.
#
# Developer tool: writes nothing into the depot (the game only writes
# $HOME/.edencrafters and its own logs) and needs the Game Mode session
# (DISPLAY/XDG_RUNTIME_DIR below).
set -uo pipefail
ulimit -c unlimited

APPID=2570210
STEAM=/var/home/armada/.local/share/Steam
LIB=/run/media/armada/sd512/steamapps
GAME="$LIB/common/Eden Crafters"
COMPAT="$LIB/compatdata/$APPID"
NATIVIZER=/var/home/armada/nativizer/nativizer

# --- Game Mode session plumbing ---------------------------------------------
export HOME=/var/home/armada
export USER=armada LOGNAME=armada
export PATH=/usr/local/bin:/usr/bin
export LANG=C.UTF-8
export XDG_RUNTIME_DIR=/run/user/1000
export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
export DISPLAY=:1
export GAMESCOPE_WAYLAND_DISPLAY=gamescope-0
export SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS=0

# --- The environment Steam exports for this app -----------------------------
export SteamAppId=$APPID SteamGameId=$APPID SteamClientLaunch=1 SteamOverlayGameId=$APPID
export SteamOS=1 SteamTenfoot=1 SteamGamepadUI=1 SteamEnv=1
export STEAM_COMPAT_CLIENT_INSTALL_PATH=$STEAM
export STEAM_COMPAT_DATA_PATH=$COMPAT
export STEAM_COMPAT_APP_ID=$APPID
export STEAM_COMPAT_INSTALL_PATH="$GAME"
export STEAM_COMPAT_LIBRARY_PATHS="$STEAM/steamapps:$LIB"
export STEAM_COMPAT_TOOL_PATHS="$STEAM/steamapps/common/SteamLinuxRuntime_4-arm64:$LIB/common/SteamLinuxRuntime_sniper"
export STEAM_COMPAT_MOUNTS="$STEAM/steamapps/common/SteamLinuxRuntime_4-arm64:$LIB/common/SteamLinuxRuntime_sniper"
export STEAM_COMPAT_MACHINE_ARCHITECTURE=aarch64-linux-gnu
export STEAM_COMPAT_SHADER_PATH="$LIB/shadercache/$APPID"
export STEAM_FOSSILIZE_DUMP_PATH="$STEAM/steamapps/shadercache/$APPID/fozpipelinesv6/steamapprun_pipeline_cache"
export STEAM_MULTIPLE_XWAYLANDS=1
export STEAM_USE_DYNAMIC_VRS=1
export MESA_SHADER_CACHE_DIR="$LIB/shadercache/$APPID"
export MESA_SHADER_CACHE_MAX_SIZE=5G
export WINEDLLOVERRIDES=dxgi=n
export DXVK_HUD=none
# Stock GL: the retail libgallium. (run-dut-mesafix.sh prepends $HOME/mesa-fix.)
export LD_LIBRARY_PATH="$GAME:$STEAM/linuxarm64"
unset JAVA_TOOL_OPTIONS || true

cd "$GAME" || { echo "eden-stock-launch: no game dir: $GAME" >&2; exit 1; }

# DesktopLauncher.main only tees stderr into this file when it already exists.
: > "$GAME/edencraftersErrorLogs.txt"

NATIVIZER_FEX_ARGS="${NATIVIZER_FEX_ARGS:---observe}"
# shellcheck disable=SC2086  # the flags must word-split
exec /usr/libexec/armada/armada-game-launch \
  "$NATIVIZER" $NATIVIZER_FEX_ARGS --measure --ignore-start 5 \
  "$STEAM/linuxarm64/steam-launch-wrapper" --oom-score-adjust 900 -- \
  "$STEAM/steamrtarm64/reaper" SteamLaunch AppId=$APPID -- \
  "$STEAM/steamapps/common/SteamLinuxRuntime_4-arm64/_v2-entry-point" --verb=waitforexitandrun -- \
  "$STEAM/compatibilitytools.d/armada-proton/proton" waitforexitandrun \
  "$GAME/jre/bin/java.exe" -Xmx6G -Duser.language=en -Duser.country=US \
  -cp AlchemistPGjar com.badlogic.gdx.backends.lwjgl.DesktopLauncher
