#!/bin/bash
# Launch the stock Eden Crafters run and sit still. Crash capture is done by the
# core_pattern hook (/etc/eden-core-hook) which the kernel calls with the
# process stopped at the fault - no gdb, no race, no multi-GB core file.
set -uo pipefail
D=$HOME/eden-diag
pkill -f 'run-dut-stock[.]sh' 2>/dev/null
pkill -f 'java[.]exe' 2>/dev/null
sleep 3
: > "$D/hook-run2.log"
setsid nohup "$HOME/nativizer/run-dut-stock.sh" > "$D/hook-run2.log" 2>&1 </dev/null &
echo "launched $(date +%T); crash hook armed at $(cat /proc/sys/kernel/core_pattern)" > "$D/run-and-wait.status"
sleep 3600
