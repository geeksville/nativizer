#!/bin/bash
# Wait for the traced Eden Crafters run to die, then record the result.
#   The crash kills the process that writes app.trace, so "no growth for 60 s" is the
#   signal (it also fires on a clean quit).  Nothing is deleted: it logs the final size,
#   sha256, the game's own log tail and any core that appeared in the window.
# Run detached:  setsid nohup bash eden-trace-collect.sh >/dev/null 2>&1 &
set -u
TR=/var/home/armada/eden-trace
APP=$TR/app.trace
GAME_LOG="/run/media/armada/sd512/steamapps/common/Eden Crafters/edencraftersLogs.txt"
LOG=$TR/collect.log
START=$TR/collect-start.txt

date +%T > "$START"
stat -c '%s %n' "$APP" >> "$START" 2>/dev/null
coredumpctl list --no-pager 2>/dev/null | tail -1 >> "$START"

: > "$LOG"
say() { echo "[$(date +%T)] $*" | tee -a "$LOG"; }

say "watching $APP (start $(stat -c %s "$APP" 2>/dev/null) bytes)"
same=0
while :; do
  s=$(stat -c %s "$APP" 2>/dev/null || echo 0)
  sleep 10
  s2=$(stat -c %s "$APP" 2>/dev/null || echo 0)
  if [ "$s" = "$s2" ]; then same=$((same + 1)); else same=0; fi
  if [ "$same" -ge 6 ]; then say "no growth for 60 s -> the writer is gone"; break; fi
  if [ $((same % 3)) -eq 0 ] && [ "$same" -ne 0 ]; then say "still growing: $s2 bytes"; fi
done

say "FINAL app.trace = $(stat -c %s "$APP" 2>/dev/null) bytes"
stat -c '%s %y %n' "$APP" >> "$LOG" 2>/dev/null
sha256sum "$APP" >> "$LOG" 2>/dev/null
say "game log tail:"; tail -6 "$GAME_LOG" 2>/dev/null | sed 's/^/    /' >> "$LOG"
say "processes left: java.exe=$(pgrep -c -f java.exe) proton=$(pgrep -c -f armada-proton)"
say "cores since start:"
coredumpctl list --since "@$(( $(date +%s) - 7200 ))" --no-pager 2>/dev/null | tail -4 | sed 's/^/    /' >> "$LOG"
echo COLLECT-WAIT-DONE | tee -a "$LOG"
