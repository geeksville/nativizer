#!/bin/bash
# Wait for the JFR-armed game run to finish, then summarise evidence.
set -u
G="/run/media/armada/sd512/steamapps/common/Eden Crafters"
OUT=$HOME/eden-diag/probe-out
RUNLOG=$HOME/.local/state/nativizer/fex/last/run.log
for i in $(seq 1 400); do
  if grep -q 'fex_log_note\|measure_cpu_temp_max_c' "$RUNLOG" 2>/dev/null; then break; fi
  sleep 2
done
{
  echo "watch end: $(date)"
  echo "jfr:"
  ls -la "$OUT"/eden.jfr* 2>/dev/null
  echo "game log tail:"
  tail -n 4 "$G/edencraftersLogs.txt" 2>/dev/null
  echo "error log bytes: $(wc -c < \"$G/edencraftersErrorLogs.txt\" 2>/dev/null || echo none)"
  head -c 900 "$G/edencraftersErrorLogs.txt" 2>/dev/null
  echo "hs_err: $(ls \"$G\"/hs_err_pid*.log 2>/dev/null | tr \"\n\" \" \")"
  echo "run.log tail:"
  tail -n 6 "$RUNLOG" 2>/dev/null
} > "$HOME/eden-diag/watch-jfr.txt" 2>&1
