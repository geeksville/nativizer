#!/bin/bash
# Wait for Steam to exit, then restore appid 2570210 LaunchOptions to the stock value,
# so it is not overwritten by Steam writing its in-memory copy on exit.
LOG=/var/home/armada/eden-diag/fix-launchopts.log
: > "$LOG"
for i in $(seq 1 400); do
  if [ "$(pgrep -c -f steamrtarm64/steam)" -eq 0 ]; then
     sleep 4   # let Steam finish writing localconfig
     echo "steam down at $(date +%T) - patching" >> "$LOG"
     python3 /var/home/armada/eden-diag/patch-launchopts.py set 2570210 "" >> "$LOG" 2>&1
     python3 /var/home/armada/eden-diag/patch-launchopts.py show >> "$LOG" 2>&1
     echo "done; steam procs now: $(pgrep -c -f steamrtarm64/steam)" >> "$LOG"
     exit 0
  fi
  sleep 3
done
echo "timed out waiting for steam to exit" >> "$LOG"
