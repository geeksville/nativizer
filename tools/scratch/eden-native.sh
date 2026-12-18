#!/bin/bash
# Run Eden Crafters NATIVELY on the Odin 3 (ARM64 Temurin 17 + ARM64
# LWJGL/LibGDX/steamworks4j payloads) -- the A/B against the FEX+Proton path.
#
# This is nativizer's runtime swap (no Proton, no FEX): the depot is untouched,
# payloads are staged into ~/.local/share/nativizer/run/2570210/.
set -uo pipefail

APPID=2570210
LIB=/run/media/armada/sd512/steamapps
GAME="$LIB/common/Eden Crafters"
NATIVIZER=/var/home/armada/nativizer/nativizer

export HOME=/var/home/armada
export USER=armada LOGNAME=armada
export PATH=/usr/local/bin:/usr/bin
export LANG=C.UTF-8
export XDG_RUNTIME_DIR=/run/user/1000
export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
export DISPLAY="${EDEN_DISPLAY:-:1}"
export GAMESCOPE_WAYLAND_DISPLAY=gamescope-0
export SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS=0

# What Steam would give the game; Steam itself must be running for Steamworks.
export SteamAppId=$APPID SteamGameId=$APPID SteamClientLaunch=1 SteamOverlayGameId=$APPID
export SteamOS=1 SteamTenfoot=1 SteamGamepadUI=1 SteamEnv=1
export MESA_SHADER_CACHE_DIR="$LIB/shadercache/$APPID"
export MESA_SHADER_CACHE_MAX_SIZE=5G

cd "$GAME" || { echo "eden-native: no game dir: $GAME" >&2; exit 1; }

# Wrapper mode: app id from SteamAppId, profile from the depot, aarch64 => swap.
exec "$NATIVIZER" --measure --ignore-start 5 "$GAME/EdenCrafters.exe"