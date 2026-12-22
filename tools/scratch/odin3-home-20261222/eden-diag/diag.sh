#!/bin/bash
# Two no-click diagnostics: (A) harmless JAVA_TOOL_OPTIONS, (B) agent only.
set -u
G="/run/media/armada/sd512/steamapps/common/Eden Crafters"
OUT=$HOME/eden-diag/probe-out
BODY=$HOME/eden-diag/diag
mkdir -p "$BODY"
: > "$BODY/summary.txt"

one() {
  local name=$1 opts=$2
  rm -f "$G/edencraftersLogs.txt" "$G"/hs_err_pid*.log "$OUT/$name.txt" "$OUT/hs_err_$name"*.log
  cd "$HOME/eden-diag" && ls "$BODY"/hs_err_* 2>/dev/null | xargs -r rm -f
  { echo "==== $name JAVA_TOOL_OPTIONS=$opts"; } >> "$BODY/summary.txt"
  cd $HOME/nativizer
  JAVA_TOOL_OPTIONS="$opts" timeout -s TERM -k 10 150 ./eden-exitdump.sh > "$BODY/$name.log" 2>&1 </dev/null
  echo "rc=$? log=$(wc -c < \"$G/edencraftersLogs.txt\" 2>/dev/null || echo missing) agent=$(wc -c < \"$OUT/exitdump-game.txt\" 2>/dev/null || echo missing)" >> "$BODY/summary.txt"
  tail -n 2 "$G/edencraftersLogs.txt" 2>/dev/null >> "$BODY/summary.txt"
  ls -la "$G"/hs_err_pid*.log "$OUT"/hs_err_*.log 2>/dev/null >> "$BODY/summary.txt"
  mv -f "$OUT/exitdump-game.txt" "$OUT/$name-exitdump.txt" 2>/dev/null
  echo DONE_$name >> "$BODY/summary.txt"
}

one harmless "-Dnativizer.diag=1"
one agentonly "-javaagent:Z:/var/home/armada/eden-diag/exitdump.jar -Dexitdump.out=Z:/var/home/armada/eden-diag/probe-out/exitdump-game.txt -XX:ErrorFile=Z:/var/home/armada/eden-diag/probe-out/hs_err_agent_%p.log"
echo ALL_DONE >> "$BODY/summary.txt"
