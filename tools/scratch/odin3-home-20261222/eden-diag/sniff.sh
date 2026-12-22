#!/bin/bash
# Snapshot both game logs every second so a session's failure-time content is
# preserved even though the next session truncates it.
set -u
G="/run/media/armada/sd512/steamapps/common/Eden Crafters"
D=$HOME/eden-diag/sniff
mkdir -p "$D"
: > "$D/index.txt"
last_main=""; last_err=""; seq=0
for i in $(seq 1 1800); do
  m=$(cat "$G/edencraftersLogs.txt" 2>/dev/null | md5sum | cut -d' ' -f1)
  e=$(cat "$G/edencraftersErrorLogs.txt" 2>/dev/null | md5sum | cut -d' ' -f1)
  if [ "$m" != "$last_main" ] || [ "$e" != "$last_err" ]; then
    seq=$((seq+1))
    cp -f "$G/edencraftersLogs.txt" "$D/main-$seq.txt" 2>/dev/null
    cp -f "$G/edencraftersErrorLogs.txt" "$D/err-$seq.txt" 2>/dev/null
    echo "$seq $(date +%H:%M:%S) main=$(wc -l < \"$D/main-$seq.txt\" 2>/dev/null) err=$(wc -c < \"$D/err-$seq.txt\" 2>/dev/null)" >> "$D/index.txt"
    last_main="$m"; last_err="$e"
  fi
  sleep 1
done
