#!/bin/bash
# Name the faulting thread after the fact: twice a second, record tid + comm for
# every process whose comm is java.exe (the Windows JVM under wine).
set -u
D=$HOME/eden-diag/tidsniff
mkdir -p "$D"
: > "$D/tasks.txt"
while true; do
  {
    echo "==== $(date +%T)"
    for p in $(ls /proc 2>/dev/null | grep -E '^[0-9]+$'); do
      [ "$(cat "/proc/$p/comm" 2>/dev/null)" = "java.exe" ] || continue
      echo "-- pid=$p"
      for t in /proc/$p/task/*; do
        [ -r "$t/comm" ] || continue
        printf '   %s %s\n' "$(basename "$t")" "$(cat "$t/comm" 2>/dev/null)"
      done
    done
  } >> "$D/tasks.txt"
  sleep 0.5
done
