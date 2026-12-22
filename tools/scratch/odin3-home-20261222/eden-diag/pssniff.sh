#!/bin/bash
# Record the process tree whenever the set of game-related processes changes,
# so we can see who restarts the JVM.
set -u
D=$HOME/eden-diag/pssniff
mkdir -p "$D"
: > "$D/index.txt"
last=""
for i in $(seq 1 1800); do
  cur=$(ps -eo pid,ppid,etimes,args 2>/dev/null | grep -iE "java.exe|EdenCrafters|proton|reaper|pressure-vessel" | grep -v grep | md5sum | cut -d' ' -f1)
  if [ "$cur" != "$last" ]; then
    { echo "==== $(date +%H:%M:%S)"; ps -eo pid,ppid,etimes,args 2>/dev/null | grep -iE "java.exe|EdenCrafters|proton|reaper|pressure-vessel|nativizer" | grep -v grep | cut -c1-130; } >> "$D/tree.txt"
    last="$cur"
  fi
  sleep 1
done
