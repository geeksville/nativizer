#!/bin/bash
# Sample the game RSS every 20 s for ~5 min, with the FREE/USE counters, to see
# whether the fixed build grows (i.e. whether deferred submits are reclaimed).
D=/var/home/armada/eden-diag
OUT=$D/soak-rss.txt
: > "$OUT"
for i in $(seq 1 40); do
  P=$(pgrep -x java.exe | head -1)
  RSS=$(sudo awk "/VmRSS/{print \$2}" /proc/$P/status 2>/dev/null)
  echo "$(date +%T) rss_kB=${RSS:-gone} FREE=$(grep -c \"^FREE\" $D/fd-free.log 2>/dev/null || echo 0) USE=$(grep -c \"^USE\" $D/fd-free.log 2>/dev/null || echo 0)" >> "$OUT"
  sleep 20
done
