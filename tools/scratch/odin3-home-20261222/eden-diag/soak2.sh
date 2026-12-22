#!/bin/bash
# Long soak: fence-heavy workload against the ASAN build (freed memory quarantined).
L=/var/home/armada/eden-diag/soak2.log
: > "$L"
echo "soak2 start $(date +%T)" >> "$L"
cd /var/home/armada || exit 1
sleep 20
DISPLAY=:1 XDG_RUNTIME_DIR=/run/user/1000 REPRO_SECS=1800 REPRO_ARGS="--fences 32 --empty-flush 2 --destroy-just-used --flushes-per-frame 8 --slots 8 --churn 4 --no-vsync" ./steam-repro.sh >> "$L" 2>&1
echo "soak2 exit=$? $(date +%T)" >> "$L"
echo SOAK2-DONE >> "$L"
