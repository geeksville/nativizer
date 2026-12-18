#!/bin/bash
# Run Eden Crafters against OUR OWN pristine, symbolised freedreno build of Mesa.
#
# Why: the retail driver is mapped in this Proton/SteamLinuxRuntime process under a
# content-hash ".file" name, so a core dump names no readable file and no unwinder
# can resolve it; and our own build has different offsets than the retail one, so
# offsets cannot be mapped through it either. Running *our* build makes the offsets
# ours by definition and the module path in the core a real file.
#
# The build is pristine - the fix (deferred teardown + ring-pinned submit) is NOT in
# it - so the crash still reproduces; it only makes the stacks nameable.
#   library : ~/mesa-sym-run/libgallium-26.3.1.so
#   sha256  : edbb8bd6ab02e4ceb10b75cdc0e6c33237f13326b3250ed8f34a842c7c6e6b06
#   symbols : ~/mesa-sym/symbolised-libgallium.nm (27208 entries, .symtab present)
#
# Identical to the stock launcher except LD_LIBRARY_PATH.
set -uo pipefail
ulimit -c unlimited

APPID=2570210
STEAM=/var/home/armada/.local/share/Steam
LIB=/run/media/armada/sd512/steamapps
GAME="$LIB/common/Eden Crafters"
COMPAT="$LIB/compatdata/$APPID"
NATIVIZER=/var/home/armada/nativizer/nativizer

export HOME=/var/home/armada
export USER=armada LOGNAME=armada
export PATH=/usr/local/bin:/usr/bin
export LANG=C.UTF-8
export XDG_RUNTIME_DIR=/run/user/1000
export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
export DISPLAY=:1
export GAMESCOPE_WAYLAND_DISPLAY=gamescope-0
export SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS=0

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
# Our pristine symbolised build first, both as the host path and as the path the
# game's mount namespace sees it under (/run/host<path>, same pattern the earlier
# ~/mesa-fix test used).
export LD_LIBRARY_PATH="$HOME/mesa-sym-run:/run/host$HOME/mesa-sym-run:$GAME:$STEAM/linuxarm64"
unset JAVA_TOOL_OPTIONS || true

cd "$GAME" || { echo "eden-sym-launch: no game dir: $GAME" >&2; exit 1; }
: > "$GAME/edencraftersErrorLogs.txt"

NATIVIZER_FEX_ARGS="${NATIVIZER_FEX_ARGS:---observe}"
# shellcheck disable=SC2086
exec /usr/libexec/armada/armada-game-launch \
  "$NATIVIZER" $NATIVIZER_FEX_ARGS --measure --ignore-start 5 \
  "$STEAM/linuxarm64/steam-launch-wrapper" --oom-score-adjust 900 -- \
  "$STEAM/steamrtarm64/reaper" SteamLaunch AppId=$APPID -- \
  "$STEAM/steamapps/common/SteamLinuxRuntime_4-arm64/_v2-entry-point" --verb=waitforexitandrun -- \
  "$STEAM/compatibilitytools.d/armada-proton/proton" waitforexitandrun \
  "$GAME/jre/bin/java.exe" -Xmx6G -Duser.language=en -Duser.country=US \
  -cp AlchemistPGjar com.badlogic.gdx.backends.lwjgl.DesktopLauncher
