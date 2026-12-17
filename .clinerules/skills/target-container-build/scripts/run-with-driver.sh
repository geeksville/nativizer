#!/bin/bash
# Run a command against a chosen driver directory, with logging kept OFF /tmp
# (the target's /tmp is a small RAM-backed tmpfs - a big log there destabilises it).
#
# Usage: run-with-driver.sh <libdir> <command...>
#   e.g. run-with-driver.sh ~/mesa-fix ./steam-repro.sh
# Env: LOG (default ~/trace/run-<timestamp>.log), EXTRA_LD_PRELOAD
set -euo pipefail

DIR=${1:?usage: run-with-driver.sh <libdir> <command...>}
shift

LOG=${LOG:-$HOME/trace/run-$(date +%Y%m%d-%H%M%S).log}
mkdir -p "$(dirname "$LOG")"

if [ -f "$DIR/libasan.so.8" ]; then
  export LD_PRELOAD="$DIR/libasan.so.8${LD_PRELOAD:+:$LD_PRELOAD}"
  ASAN=yes
else
  ASAN=no
fi
export LD_LIBRARY_PATH="$DIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export LIBGL_DRIVERS_PATH="$DIR${LIBGL_DRIVERS_PATH:+:$LIBGL_DRIVERS_PATH}"
if [ -n "${EXTRA_LD_PRELOAD:-}" ]; then
  export LD_PRELOAD="$EXTRA_LD_PRELOAD${LD_PRELOAD:+:$LD_PRELOAD}"
fi

printf 'run-with-driver: dir=%s asan=%s log=%s\n' "$DIR" "$ASAN" "$LOG" | tee -a "$LOG"
printf 'run-with-driver: ld_library_path=%s\n' "$LD_LIBRARY_PATH" >>"$LOG"

rc=0
"$@" >>"$LOG" 2>&1 || rc=$?
printf 'run-with-driver: exit=%s\n' "$rc" | tee -a "$LOG"
exit "$rc"
