#!/bin/bash
# Wait for the agent-armed game run to end, then extract exit/uncaught evidence.
set -u
G="/run/media/armada/sd512/steamapps/common/Eden Crafters"
OUT=$HOME/eden-diag/probe-out
RUNLOG=$HOME/.local/state/nativizer/fex/last/run.log
for i in $(seq 1 400); do
  if grep -q 'fex_log_note\|measure_cpu_temp_max_c' "$RUNLOG" 2>/dev/null; then break; fi
  sleep 2
done
sleep 2
{
  echo "collect end: $(date)"
  echo "==== checkExit block ===="
  grep -a -n -A 45 'checkExit' "$OUT/exitdump-game.txt" 2>/dev/null | head -70
  echo "==== uncaught ===="
  grep -a -n -A 30 'UNCAUGHT' "$OUT/exitdump-game.txt" 2>/dev/null | head -45
  echo "==== last snapshot: main thread ===="
  awk '/^==== snapshot/{buf=""} {buf=buf $0 "\n"} END{print buf}' "$OUT/exitdump-game.txt.last" 2>/dev/null | grep -a -A 22 '^-- main ' | head -26
  echo "==== game log tail ===="
  tail -n 5 "$G/edencraftersLogs.txt" 2>/dev/null
  echo "==== error log ===="
  wc -c "$G/edencraftersErrorLogs.txt" 2>/dev/null || echo none
  head -c 1200 "$G/edencraftersErrorLogs.txt" 2>/dev/null
  echo "==== hs_err ===="
  ls -la "$G"/hs_err_pid*.log 2>/dev/null | head -3
  echo "==== files ===="
  ls -la "$OUT"/exitdump-game.txt* 2>/dev/null
  tail -n 4 "$RUNLOG" 2>/dev/null
} > "$HOME/eden-diag/collect.txt" 2>&1
echo DONE >> "$HOME/eden-diag/collect.txt"
