#!/usr/bin/env bash
# Runs No Man's Sky through Machlator on the device, outside Steam, and keeps
# every artefact of that run in one folder. This is the fast loop for triage and
# for testing a patched Machlator: no Steam restart, no compat-tool plumbing.
#
#   ./run-nms.sh                      # 90 s, --debug, Vela layer off
#   SECS=30 ./run-nms.sh              # shorter
#   DEBUG=0 ./run-nms.sh              # info log (smaller; no [I/MLR_*] detail)
#   VELA=on ./run-nms.sh              # keep the device's Vela NPU layer + GPU spoof
#   TRACE_SIGNALS=1 ./run-nms.sh      # a patched runtime: report guest-handled fatal signals (Stage 1)
#   MACHLATOR_BIN=dev ./run-nms.sh    # the machlator-dev compat tool (tools/build-machlator.sh --install)
#
# The run's log, stdout/stderr and a summary land in
# ~/nms-probe/runs/<timestamp>/ ; `tools/nms.sh` pulls them to the workstation.
set -uo pipefail

APP=${NMS_APP:-"/run/media/armada/sd512/steamapps/common/No Man's Sky/No Man's Sky.app"}
case ${MACHLATOR_BIN:-} in
  '')   BIN=$HOME/.local/share/Steam/compatibilitytools.d/machlator/machlator ;;      # the Armada package
  dev)  BIN=$HOME/.local/share/Steam/compatibilitytools.d/machlator-dev/machlator ;;  # tools/build-machlator.sh --install
  *)    BIN=${MACHLATOR_BIN/#\~/$HOME} ;;                                             # a ~/… is not expanded by itself
esac
ROOT=${NMS_PROBE_ROOT:-$HOME/nms-probe}
DATA=$ROOT/data
SECS=${SECS:-90}
DEBUG=${DEBUG:-1}
VELA=${VELA:-off}
TRACE_SIGNALS=${TRACE_SIGNALS:-0}
DISPLAY_=${DISPLAY_:-:1}
STAMP=$(date +%Y-%m-%d_%H%M%S)
OUT=$ROOT/runs/$STAMP

[ -x "$BIN" ] || { echo "run-nms.sh: no machlator at $BIN (set MACHLATOR_BIN)" >&2; exit 2; }
[ -d "$APP" ] || { echo "run-nms.sh: no game bundle at $APP (set NMS_APP)" >&2; exit 2; }
mkdir -p "$DATA/logs" "$OUT"

# Steam's environment, as much as steam_bridge needs to find the ARM64 client.
export DISPLAY=$DISPLAY_
export SteamAppId=275850 SteamGameId=275850 STEAM_COMPAT_APP_ID=275850
export STEAM_COMPAT_CLIENT_INSTALL_PATH=$HOME/.local/share/Steam
[ -f "$HOME/.local/share/Steam/linuxarm64/steamclient.so" ] && \
  export MACHLATOR_STEAM_LIBDIR=$HOME/.local/share/Steam/linuxarm64
export MESA_SHADER_CACHE_DIR=$ROOT/shadercache

# Steam's x86 overlay hooks and stale layer lists must not leak into the run.
unset LD_PRELOAD LD_LIBRARY_PATH VK_INSTANCE_LAYERS VK_LAYER_PATH STEAM_COMPAT_DATA_PATH
if [ "$VELA" != on ]; then
  # The upscale plugin's implicit layers spoof an NVIDIA GPU and hook vkCmdDraw;
  # keep them out of the baseline unless asked for.
  export DISABLE_VELA_NPU=1 DISABLE_VELA_NPUSR=1
fi
# A runtime with MACHLATOR_TRACE_SIGNALS (merged upstream) reports a guest-handled fatal signal before the
# guest's own crash handler runs (tools/build-machlator.sh, Stage 1).
[ "$TRACE_SIGNALS" = 1 ] && export MACHLATOR_TRACE_SIGNALS=1
# The launcher's perf diagnostics (GPU profiling, driver stats, the present brightness probe): MACHLATOR_PERF_DIAG=1
# from the workstation says what the presented swapchain image held, frame by frame.
# The diagnostic switches below count only with a value: an empty one (how a wrapper passes an unset variable) must not
# switch anything on (an empty MACHLATOR_SWAP_CLEAR once painted the drawable magenta).
for v in MACHLATOR_PERF_DIAG MACHLATOR_BINDLESS_FALLBACK MACHLATOR_NO_DEPTH MACHLATOR_NO_BLEND MACHLATOR_SWAP_CLEAR \
         MACHLATOR_SHADER_AUDIT; do
  [ -n "${!v:-}" ] || unset "$v"   # they arrive exported (ssh sets them); an empty one is dropped entirely
done

ARGS=(--data "$DATA" --log "$OUT/run.log")
[ "$DEBUG" = 1 ] && ARGS+=(--debug)

printf '%s\n' "$BIN" "${ARGS[@]}" "$APP" > "$OUT/cmd.txt"
env | grep -E '^(DISPLAY|Steam|STEAM|MACHLATOR|MESA|DISABLE_VELA)=' | sort > "$OUT/env.txt"

echo "run-nms.sh: $APP"
echo "            bin $BIN"
echo "            data $DATA, out $OUT, ${SECS}s, debug=$DEBUG vela=$VELA trace-signals=$TRACE_SIGNALS"
timeout -s TERM --kill-after 15 "$SECS" "$BIN" "${ARGS[@]}" "$APP" \
  > "$OUT/stdout.txt" 2> "$OUT/stderr.txt"
RC=$?
echo "run-nms.sh: rc=$RC"

{
  echo "== rc=$RC secs=$SECS debug=$DEBUG vela=$VELA trace-signals=$TRACE_SIGNALS"
  echo "== frames presented (0 = none, i.e. the black screen)"
  frames=$(grep -ac 'Present frame #' "$OUT/run.log" 2>/dev/null)
  echo "frames presented: ${frames:-0} sample(s) in the log; the last one:"
  grep -a 'Present frame #' "$OUT/run.log" 2>/dev/null | tail -1 | cut -c1-170 | sed 's/^/  /'
  grep -c 'Frame stall' "$OUT/run.log" 2>/dev/null | sed 's/^/frame-stall samples: /'
  echo "== guest faults and stalls"
  grep -nE 'Caught SIG|CRASH SIGNAL|No first frame|Frame stall:' \
    "$OUT/run.log" "$OUT/stdout.txt" "$OUT/stderr.txt" 2>/dev/null | cut -c1-160 | head -12
  echo "== runtime crash report (with TRACE_SIGNALS=1)"
  grep -nE 'MACHLATOR_TRACE_SIGNALS|guest crash handler|CRASH SIGNAL|PC: 0x|LR: 0x|Memory at the registers|^  x[0-9]+=|^  #' \
    "$OUT/run.log" "$OUT/stderr.txt" 2>/dev/null | cut -c1-220 | head -24
  echo "== missing pieces (informational)"
  grep -nE 'Unimplemented|UNRESOLVED (ObjC class|import)' \
    "$OUT/run.log" 2>/dev/null | cut -c1-140 | head -8
  echo "== MainThread"
  grep -m1 "MainThread'" "$OUT/run.log" 2>/dev/null | cut -c1-400
  echo "== present brightness (MACHLATOR_PERF_DIAG=1)"
  grep -a 'Flash probe' "$OUT/run.log" 2>/dev/null | cut -c1-210 | tail -6
  echo "== last 10 log lines"
  tail -10 "$OUT/run.log" 2>/dev/null | cut -c1-200
} > "$OUT/summary.txt" 2>&1
sed -n '1,30p' "$OUT/summary.txt"
echo "run-nms.sh: kept $OUT"
