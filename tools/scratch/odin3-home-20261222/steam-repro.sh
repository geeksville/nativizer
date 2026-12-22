#!/bin/sh
# Stand-in "game" for the freedreno threaded-context submit/ring UAF harness.
#
# Add THIS FILE as a NON-STEAM GAME in Steam, then launch it from Game Mode.  That
# matters: a window Steam did not launch is never composited on this device, so only
# a Steam-launched run is "the way a game is launched".
#
# It logs to /tmp/steam-repro.log and the env Steam gave it to /tmp/steam-repro.env,
# so the run can be checked entirely over ssh.  Optional knobs (no Steam changes
# needed for an A/B):
#   /var/home/armada/mesa-lib-dir  one line: directory holding a libgallium to put
#                                  in front of the system one via LD_LIBRARY_PATH
#   REPRO_SECS                     run length in seconds (default 600)
#   REPRO_ARGS                     extra arguments for the repro
set -u

cd /var/home/armada || exit 1
LOG=/var/home/armada/eden-trace/steam-repro.log
: > "$LOG"
echo "steam-repro: launched $(date +%F_%T) args=$*" >> "$LOG"
echo "steam-repro: uname=$(uname -rm)" >> "$LOG"

# Record the environment Steam/gamescope provided (allowlist; identity vars dropped).
{
  echo "== environment as Steam launched it =="
  env | grep -E "^(DISPLAY|WAYLAND_DISPLAY|XDG_RUNTIME_DIR|XAUTHORITY|LD_PRELOAD|LD_LIBRARY_PATH|MESA_|GALLIUM_|GAMESCOPE|STEAM_COMPAT_|STEAM_RUNTIME|STEAM_OVERLAY|SDL_|MANGOHUD|ENABLE_GAMESCOPE|VK_|PROTON|DXVK|__GL)" | grep -v -i -E "steamuser|steamappuser" | sort
} > /tmp/steam-repro.env 2>&1

SECS=${REPRO_SECS:-600}
if [ -s /var/home/armada/mesa-lib-dir ]; then
  LIBS=$(head -1 /var/home/armada/mesa-lib-dir)
  if [ -n "$LIBS" ]; then
    LD_LIBRARY_PATH="$LIBS:${LD_LIBRARY_PATH:-}"
    export LD_LIBRARY_PATH
    echo "steam-repro: LD_LIBRARY_PATH=$LD_LIBRARY_PATH" >> "$LOG"
if [ -n "${LIBS:-}" ] && [ -f "$LIBS/libasan.so.8" ]; then
  ASAN_OPTIONS="detect_leaks=0:abort_on_error=1:quarantine_size_mb=512:malloc_context_size=24"
  LD_PRELOAD="$LIBS/libasan.so.8${LD_PRELOAD:+:$LD_PRELOAD}"
  export ASAN_OPTIONS LD_PRELOAD
  echo "steam-repro: ASAN preloaded from $LIBS" >> "$LOG"
fi

  fi
fi

echo "steam-repro: running repro --fullscreen --seconds $SECS ${REPRO_ARGS:-}" >> "$LOG"
vblank_mode=0 FD_FREE_LOG=/var/home/armada/eden-trace/fd-free.log MESA_GLTHREAD=true GALLIUM_THREAD=1 exec /var/home/armada/repro --fullscreen --seconds "$SECS" ${REPRO_ARGS:-} >> "$LOG" 2>&1
