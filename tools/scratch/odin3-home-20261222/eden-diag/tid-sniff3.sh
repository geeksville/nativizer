#!/bin/bash
# Snapshot tid->comm AND the libgallium load base for the game process tree, so the FREE/DEL log
# backtraces can be symbolised and attributed to a named thread.
OUT=/var/home/armada/eden-trace/tidmap.txt
: > "$OUT"
for i in $(seq 1 600); do
  for p in $(pgrep -f "AlchemistPGjar" 2>/dev/null) $(pgrep -f "armada-proton/files" 2>/dev/null); do
    grep -m1 "libgallium.*\.so" /proc/$p/maps 2>/dev/null | awk "{print \$1, \$6}" | while read rng path; do
      s=${rng%%-*}
      grep -q "^BASE $s " "$OUT" 2>/dev/null || echo "BASE $s $path pid=$p" >> "$OUT"
    done
    for t in /proc/$p/task/*; do
      [ -r "$t/comm" ] || continue
      tid=$(basename "$t"); comm=$(cat "$t/comm" 2>/dev/null)
      grep -q "^$tid " "$OUT" 2>/dev/null || echo "$tid $comm pid=$p" >> "$OUT"
    done
  done
  sleep 2
done
echo SNIFF-DONE >> "$OUT"
