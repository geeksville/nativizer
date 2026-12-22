#!/bin/bash
# Decompress the crash core (into $HOME - /tmp is a small tmpfs) and unwind
# every thread with eu-stack, as root on the core FILE: no ptrace, so nothing
# to disturb and no gdb solib assert.
set -uo pipefail
PID=${1:-713208}
D=/var/home/armada/eden-diag
CORE="$D/core.$PID"
OUT="$D/eu.$PID.txt"
rm -f "$CORE" "$OUT"
{
  echo "harvest: dumping $PID at $(date +%T)"
  sudo coredumpctl dump -o "$CORE" "$PID" 2>&1 | tail -2
  echo "harvest: core size $(stat -c %s "$CORE" 2>/dev/null)"
  sudo eu-stack --core "$CORE" -n 64 > "$OUT" 2>&1
  echo "harvest: eu-stack rc=$? lines=$(wc -l < "$OUT" 2>/dev/null) threads=$(grep -c '^TID' "$OUT" 2>/dev/null) at $(date +%T)"
} >> "$D/harvest.log" 2>&1
