#!/bin/bash
# Wait for the ASAN build, then run the harness against it.  ASAN quarantines freed memory, so the
# use-after-free this harness performs should abort with a full report.
LOG=/var/home/armada/eden-diag/asan-run.log
: > "$LOG"
while ! grep -q ASAN-BUILD-DONE /var/home/armada/eden-diag/asan-build.log 2>/dev/null; do sleep 10; done
sleep 3
echo /var/home/armada/mesa-asan > /var/home/armada/mesa-lib-dir
echo "knob: $(cat /var/home/armada/mesa-lib-dir)" >> "$LOG"
ls -l /var/home/armada/mesa-asan >> "$LOG" 2>&1
A=$(ls /run/user/1000/xauth* 2>/dev/null | head -1)
D=""
for d in :1 :0; do
  DISPLAY=$d XAUTHORITY=${A:-} XDG_RUNTIME_DIR=/run/user/1000 timeout 6 glxinfo -B >/dev/null 2>&1 && D=$d && break
done
echo "display=$D xauth=${A:-none}" >> "$LOG"
cd /var/home/armada || exit 1
pkill -x repro || true
rm -f /tmp/fd-free.log /tmp/steam-repro.log
if [ -n "$D" ]; then
  DISPLAY=$D XAUTHORITY=${A:-} XDG_RUNTIME_DIR=/run/user/1000 REPRO_SECS=40 ./steam-repro.sh >> "$LOG" 2>&1
  echo "harness exit=$?" >> "$LOG"
  echo "--- fd-free counts ---" >> "$LOG"
  awk "{print \$1}" /tmp/fd-free.log 2>/dev/null | sort | uniq -c | sort -rn | head -3 >> "$LOG"
else
  echo "no display - cannot run" >> "$LOG"
fi
echo ASAN-RUN-DONE >> "$LOG"
