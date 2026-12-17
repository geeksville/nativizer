#!/usr/bin/env bash
# Thin workstation wrapper around the on-device No Man's Sky triage tooling.
#
#   ./nms.sh run [SECS]          run it on the device, pull the log into artifacts/
#   ./nms.sh collect             pull the log of the last *Steam* launch
#   ./nms.sh symbolize [args…]   run tools/symbolize.py on the device with args
#   ./nms.sh steam               print the compat-tool / launch-option facts
#
# Env: MAC_HOST (default odin3), MAC_WORK (device dir, default ~/nms-probe),
#      SECS, DEBUG=0|1, VELA=on|off, TRACE_SIGNALS=0|1, MACHLATOR_BIN — passed to run-nms.sh.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
host=${MAC_HOST:-odin3}
artifacts=$repo/mac-experiment/artifacts

ssh_cmd=(ssh -o BatchMode=yes "$host")

# rsync does not expand $HOME on the far side: ask the device once, use absolute paths.
work=${MAC_WORK:-$("${ssh_cmd[@]}" 'printf %s "$HOME"' 2>/dev/null)/nms-probe}
[ -n "$work" ] || { echo "nms.sh: cannot reach $host" >&2; exit 1; }

usage() { sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }

# The device's python has no demangler; c++filt on the workstation does.
demangle() {
  command -v c++filt >/dev/null 2>&1 || return 0
  # Mach-O prefixes every symbol with '_' (`__Z12HandleSignali`); c++filt wants `_Z…`.
  sed 's/__Z/_Z/g' "$1" | c++filt > "$1.demangled" && mv "$1.demangled" "$1"
}

case ${1:-} in
  run)
    secs=${2:-${SECS:-90}}
    debug=${DEBUG:-1}
    vela=${VELA:-off}
    trace=${TRACE_SIGNALS:-0}
    mlr=${MACHLATOR_BIN:-}
    # shellcheck disable=SC2086  # $work is an absolute device path
    "${ssh_cmd[@]}" "mkdir -p $work && cat > $work/run-nms.sh" < "$here/run-nms.sh"
    rsync -a "$here/symbolize.py" "$host:$work/symbolize.py"
    # shellcheck disable=SC2029,SC2086
    "${ssh_cmd[@]}" "SECS='$secs' DEBUG='$debug' VELA='$vela' TRACE_SIGNALS='$trace' MACHLATOR_BIN='$mlr' \
      MACHLATOR_PERF_DIAG='${MACHLATOR_PERF_DIAG:-}' \
      MACHLATOR_BINDLESS_FALLBACK='${MACHLATOR_BINDLESS_FALLBACK:-}' \
      MACHLATOR_NO_DEPTH='${MACHLATOR_NO_DEPTH:-}' MACHLATOR_NO_BLEND='${MACHLATOR_NO_BLEND:-}' \
      MACHLATOR_SWAP_CLEAR='${MACHLATOR_SWAP_CLEAR:-}' \
      MACHLATOR_SHADER_AUDIT='${MACHLATOR_SHADER_AUDIT:-}' \
      bash $work/run-nms.sh"
    rc=$?
    stamp=$("${ssh_cmd[@]}" "ls -1 $work/runs | tail -1" 2>/dev/null)
    if [ -n "$stamp" ]; then
      mkdir -p "$artifacts/runs/$stamp"
      # shellcheck disable=SC2086
      rsync -a "$host:$work/runs/$stamp/" "$artifacts/runs/$stamp/"
      echo "nms.sh: artifacts/runs/$stamp/"
      # name every No Man's Sky+0x… and machlator+0x… in the log (the unstripped dev tool, when it is installed)
      # shellcheck disable=SC2086
      mlrdev=$("${ssh_cmd[@]}" 'p=$HOME/.local/share/Steam/compatibilitytools.d/machlator-dev/machlator; \
        [ -x "$p" ] && printf %s "$p"')
      # shellcheck disable=SC2086
      "${ssh_cmd[@]}" "python3 $work/symbolize.py ${mlrdev:+--machlator $mlrdev} \
        --log $work/runs/$stamp/run.log" > "$artifacts/runs/$stamp/symbolized.txt" 2>&1
      demangle "$artifacts/runs/$stamp/symbolized.txt"
      sed -n '1,40p' "$artifacts/runs/$stamp/symbolized.txt"
    fi
    exit $rc
    ;;
  collect)
    appid=${2:-275850}
    stamp=$(date +%Y-%m-%d_%H%M%S)
    dest=$artifacts/steam-$stamp
    mkdir -p "$dest"
    # The compatdata library may be on the SD card; find it on the device.
    path=$("${ssh_cmd[@]}" "ls -d \$HOME/.local/share/Steam/steamapps/compatdata/$appid/machlator/logs \
      /run/media/*/steamapps/compatdata/$appid/machlator/logs 2>/dev/null | head -1")
    [ -n "$path" ] || { echo "nms.sh: no machlator logs for appid $appid" >&2; exit 1; }
    rsync -a "$host:$path/" "$dest/"
    echo "nms.sh: $dest ($(ls -1 "$dest" | tr '\n' ' '))"
    ;;
  symbolize)
    shift
    rsync -a "$here/symbolize.py" "$host:$work/symbolize.py"
    out=$(mktemp)
    # shellcheck disable=SC2086
    "${ssh_cmd[@]}" "python3 $work/symbolize.py $(printf '%q ' "$@")" > "$out" 2>&1
    demangle "$out"
    cat "$out"
    rm -f "$out"
    ;;
  steam)
    "${ssh_cmd[@]}" 'ct=$HOME/.local/share/Steam/compatibilitytools.d/machlator; \
      echo "compat tool: $(cat $ct/version 2>/dev/null)"; \
      grep -n -A3 "275850" $HOME/.local/share/Steam/config/config.vdf | grep -m1 -A2 name; \
      grep -m1 -A1 LaunchOptions $HOME/.local/share/Steam/userdata/*/config/localconfig.vdf; \
      ls -1 /run/media/*/steamapps/appmanifest_275850.acf 2>/dev/null'
    ;;
  *) usage ;;
esac
