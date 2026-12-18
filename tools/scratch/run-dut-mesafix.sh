#!/bin/bash
# Run Eden Crafters' stock Steam launch (Proton 11 ARM64 / FEX) through
# nativizer's FEX debug capture.
#
# Developer tool: it writes nothing into the depot (the game itself only writes
# $HOME/.edencrafters and its own logs) and must be run from a shell with access
# to the Game Mode session (DISPLAY + XDG_RUNTIME_DIR below).
#
# The command line is exactly the one Steam logs in console_log.txt for appid
# 2570210; the exported environment mirrors what Steam gives that launch.
set -uo pipefail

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
export LD_LIBRARY_PATH="$HOME/mesa-fix:/run/host$HOME/mesa-fix:$GAME:$STEAM/linuxarm64"

cd "$GAME" || { echo "eden-fex-debug: no game dir: $GAME" >&2; exit 1; }

# nativizer runs *inside* armada-game-launch, so it starts with the
# FEX_APP_CONFIG that wrapper generated. The wow64/arm64ec FEX in Proton reads
# only that file, so --fex-debug merges its log/isolation keys into it.
# Override the flags (e.g. NATIVIZER_FEX_ARGS=--fex-debug=jit) to run an
# isolation experiment; everything lands under
# ~/.local/state/nativizer/fex/<appid>-<epoch>/.
# Exit-dump agent: injected only via the child env, nothing on disk changes.
export JAVA_TOOL_OPTIONS="-javaagent:Z:/var/home/armada/eden-diag/exitdump.jar -Djava.security.manager=allow -Dexitdump.out=Z:/var/home/armada/eden-diag/probe-out/exitdump-game.txt -Dexitdump.period=60000"
# Clean profile: supervised+measured observation, but no --fex-debug capture
# (that sets PROTON_LOG/FEX_SILENTLOG and makes FEX log every SMC event), and
# the agent snapshots every 60s instead of every 2s.
NATIVIZER_FEX_ARGS="${NATIVIZER_FEX_ARGS:---observe}"
# shellcheck disable=SC2086  # the flags must word-split
# The game tees stderr to this file only if it already exists at launch\n# (see DesktopLauncher.main), so pre-create it: otherwise the error log stays empty.\n: > "$GAME/edencraftersErrorLogs.txt"\n\nexec /usr/libexec/armada/armada-game-launch \
  "$NATIVIZER" $NATIVIZER_FEX_ARGS --measure --ignore-start 5 \
  "$STEAM/linuxarm64/steam-launch-wrapper" --oom-score-adjust 900 -- \
  "$STEAM/steamrtarm64/reaper" SteamLaunch AppId=$APPID -- \
  "$STEAM/steamapps/common/SteamLinuxRuntime_4-arm64/_v2-entry-point" --verb=waitforexitandrun -- \
  "$STEAM/compatibilitytools.d/armada-proton/proton" waitforexitandrun \
  "$GAME/jre/bin/java.exe" -Xmx6G -Duser.language=en -Duser.country=US \
  -cp AlchemistPGjar com.badlogic.gdx.backends.lwjgl.DesktopLauncher