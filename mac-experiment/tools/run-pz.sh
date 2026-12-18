#!/usr/bin/env bash
# Runs the macOS build of Project Zomboid (appid 108600) through the dev Machlator, outside Steam:
# the fast loop for the JVM / OpenGL boot triage (no Steam restart, no compat-tool plumbing).
#
#   ./run-pz.sh                                      # 90 s, --debug
#   SECS=40 ./run-pz.sh                              # shorter
#   JAVAOPTS='-Xlog:exceptions=info' ./run-pz.sh     # the JVM's own diagnostics (through _JAVA_OPTIONS)
#   MACHLATOR_BIN=dev ./run-pz.sh                    # the machlator-dev compat tool (the default when set to 'dev')
#
# The run's log, stdout/stderr and a short triage summary land in ~/pz-probe/runs/<timestamp>/.
set -uo pipefail

APP=${PZ_APP:-"/run/media/armada/sd512/steamapps/common/ProjectZomboid/Project Zomboid.app"}
case ${MACHLATOR_BIN:-} in
  '')   BIN=$HOME/.local/share/Steam/compatibilitytools.d/machlator/machlator ;;      # the Armada package
  dev)  BIN=$HOME/.local/share/Steam/compatibilitytools.d/machlator-dev/machlator ;;  # build-machlator.sh --install
  *)    BIN=${MACHLATOR_BIN/#\~/$HOME} ;;
esac
ROOT=${PZ_PROBE_ROOT:-$HOME/pz-probe}
DATA=$ROOT/data
SECS=${SECS:-90}
DEBUG=${DEBUG:-1}
DISPLAY_=${DISPLAY_:-:1}
STAMP=$(date +%Y-%m-%d_%H%M%S)
OUT=$ROOT/runs/$STAMP

[ -x "$BIN" ] || { echo "run-pz.sh: no machlator at $BIN (set MACHLATOR_BIN)" >&2; exit 2; }
[ -d "$APP" ] || { echo "run-pz.sh: no game bundle at $APP (set PZ_APP)" >&2; exit 2; }
mkdir -p "$DATA/logs" "$OUT"

# Steam's environment, as much as steam_bridge needs to find the ARM64 client.
export DISPLAY=$DISPLAY_
export SteamAppId=108600 SteamGameId=108600 STEAM_COMPAT_APP_ID=108600
export STEAM_COMPAT_CLIENT_INSTALL_PATH=$HOME/.local/share/Steam
[ -f "$HOME/.local/share/Steam/linuxarm64/steamclient.so" ] && \
  export MACHLATOR_STEAM_LIBDIR=$HOME/.local/share/Steam/linuxarm64
export MESA_SHADER_CACHE_DIR=$ROOT/shadercache
# Steam's x86 overlay hooks and stale layer lists must not leak into the run.
unset LD_PRELOAD LD_LIBRARY_PATH VK_INSTANCE_LAYERS VK_LAYER_PATH STEAM_COMPAT_DATA_PATH
export DISABLE_VELA_NPU=1 DISABLE_VELA_NPUSR=1
# The bundle's launcher passes its own options; _JAVA_OPTIONS is how this harness adds the JVM's diagnostics.
[ -n "${JAVAOPTS:-}" ] && export _JAVA_OPTIONS="$JAVAOPTS"
printf 'JAVAOPTS=%s\n' "${JAVAOPTS:-<none>}" > "$OUT/_javaopts.txt"

ARGS=(--data "$DATA" --log "$OUT/run.log")
[ "$DEBUG" = 1 ] && ARGS+=(--debug)
printf '%s\n' "$BIN" "${ARGS[@]}" "$APP" > "$OUT/cmd.txt"
env | grep -E '^(_JAVA_OPTIONS|DISPLAY|Steam|STEAM|MACHLATOR|MESA|DISABLE_VELA)' | sort > "$OUT/env.txt"

echo "run-pz.sh: $APP"
timeout -s TERM --kill-after 10 "$SECS" "$BIN" "${ARGS[@]}" "$APP" > "$OUT/stdout.txt" 2> "$OUT/stderr.txt"
rc=$?
echo "run-pz.sh: rc=$rc out=$OUT"

# --- the triage summary: the lines that say how far the game got ----------------------------------------------
echo '--- JVM boot ---'
grep -ahE 'Picked up _JAVA_OPTIONS|Error occurred during initialization|Could not find Java|OutOfMemory|LinkageError|UnsatisfiedLinkError|ClassNotFoundException' \
  "$OUT/run.log" "$OUT/stdout.txt" "$OUT/stderr.txt" 2>/dev/null | sed -E 's/^[^:]*: //' | sort -u | head -8
echo '--- first missing symbol / message ---'
grep -ahE 'CALL UNRESOLVED|UNRESOLVED import|A required function is missing|Cannot open|Not implemented' "$OUT/run.log" 2>/dev/null | \
  sed -E 's/^\[[^]]*\] //' | sort -u | head -8
echo '--- GL / window ---'
grep -ahE 'NSOpenGL|CGL|EGL|glfw|OpenGL|GL_VERSION|Present frame' "$OUT/run.log" 2>/dev/null | \
  sed -E 's/^\[[^]]*\] //' | sort -u | head -8
echo '--- crash ---'
echo "CRASH SIGNAL lines: $(grep -acE 'CRASH SIGNAL' "$OUT/run.log" 2>/dev/null)"
tail -3 "$OUT/run.log" 2>/dev/null | cut -c1-140
