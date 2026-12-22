#!/bin/bash
# Record tid + comm for every process whose command line mentions the game
# launcher (the wrapper *and* the JVM), twice a second, so the faulting thread
# reported by the wine guard can be named after the fact.
set -u
D=$HOME/eden-diag/tidsniff
mkdir -p "$D"
: > "$D/tasks.txt"
for i in $(seq 1 7200); do
  {
    echo "==== $(date +%T)"
    for p in $(pgrep -f DesktopLauncher 2>/dev/null); do
      c=$(cat "/proc/$p/comm" 2>/dev/null)
      echo "-- pid=$p comm=$c"
      for t in /proc/$p/task/*; do
        [ -r "$t/comm" ] || continue
        printf '   %s %s\n' "$(basename "$t")" "$(cat "$t/comm" 2>/dev/null)"
      done
    done
  } >> "$D/tasks.txt"
  sleep 0.5
done
