#!/bin/bash
set -u
D=$HOME/eden-diag/proc-maps; mkdir -p "$D"; : > "$D/maps.txt"
while true; do
  for p in $(ls /proc 2>/dev/null | grep -E '^[0-9]+$'); do
    [ "$(cat /proc/$p/comm 2>/dev/null)" = "java.exe" ] || continue
    {
      echo "==== $(date +%T) pid=$p"
      grep -a -E 'r-xp|rwxp' /proc/$p/maps 2>/dev/null | grep -a -E '\.file|libgallium|fex' | tail -25
      for m in $(grep -a -E '\.file' /proc/$p/maps 2>/dev/null | awk '{print $1}'); do
        echo "   map_file $m -> $(readlink /proc/$p/map_files/$m 2>/dev/null)"
      done
    } >> "$D/maps.txt"
  done
  sleep 2
done
