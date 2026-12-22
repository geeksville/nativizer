#!/bin/bash
# Wait for the fence-instrumented build, then run the fence-heavy workload against it and
# report the fd_free_log tag histogram (FENCE-*, DEL_*, USE).
L=/var/home/armada/eden-diag/fence-run.log
: > "$L"
while ! grep -q FENCE-BUILD-DONE /var/home/armada/eden-diag/fence-build.log 2>/dev/null; do sleep 10; done
sleep 3
echo /var/home/armada/mesa-fence > /var/home/armada/mesa-lib-dir
cd /var/home/armada || exit 1
pkill -x repro
rm -f /tmp/fd-free.log /tmp/steam-repro.log
echo "run start $(date +%T)" >> "$L"
DISPLAY=:1 XDG_RUNTIME_DIR=/run/user/1000 REPRO_SECS=45 REPRO_ARGS="--fences 64 --empty-flush 4 --destroy-just-used --flushes-per-frame 8 --slots 8 --churn 4 --no-vsync" ./steam-repro.sh >> "$L" 2>&1
echo "run exit=$? $(date +%T)" >> "$L"
echo "--- tag histogram ---" >> "$L"
awk "{print \$1}" /tmp/fd-free.log 2>/dev/null | sort | uniq -c | sort -rn | head -10 >> "$L"
echo "--- SET vs CREATE ---" >> "$L"
echo "create=$(grep -ac FENCE-CREATE /tmp/fd-free.log) set=$(grep -ac FENCE-SET /tmp/fd-free.log) wait=$(grep -ac FENCE-WAIT\" /tmp/fd-free.log) wait_null=$(grep -ac FENCE-WAIT-NULL /tmp/fd-free.log)" >> "$L"
echo FENCE-RUN-DONE >> "$L"
