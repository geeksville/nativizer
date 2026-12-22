#!/bin/bash
# Long ASAN soak with the fence-heavy workload (mesa#17138 shape).
L=/var/home/armada/eden-diag/fence-soak.log
: > "$L"
echo "soak start $(date +%T)" >> "$L"
cd /var/home/armada || exit 1
DISPLAY=:1 XDG_RUNTIME_DIR=/run/user/1000 REPRO_SECS=900 REPRO_ARGS="--fences 64 --empty-flush 4 --destroy-just-used --flushes-per-frame 8 --slots 8 --churn 4 --no-vsync" ./steam-repro.sh >> "$L" 2>&1
echo "soak exit=$? $(date +%T)" >> "$L"
echo SOAK-DONE >> "$L"
