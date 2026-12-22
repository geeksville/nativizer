#!/bin/bash
# Collect data for the "no TEB in the signal handler" fault:
#   * kill any previous run,
#   * start the per-second thread-id/comm sniffer,
#   * start the game with FEX_TRACE_SMC=1 (so the FEX log carries
#     "Passing through exception fault: ... guest_rip: ...") and the exit-dump
#     agent, using the pre-created error log.
set -u
pkill -f "agentjava-errlog"
pkill -f "Eden Crafters/jre/bin/java.exe"
sleep 3
echo "cores_before=$(coredumpctl list 2>/dev/null | wc -l)"
rm -f "$HOME/eden-diag/probe-out/exitdump-game.txt"
rm -f "$HOME/eden-diag/tidsniff/tasks.txt"
setsid nohup "$HOME/eden-diag/tidsniff.sh" >/dev/null 2>&1 </dev/null &
cd "$HOME/nativizer" || exit 1
FEX_TRACE_SMC=1 setsid nohup timeout -s TERM -k 15 900 ./run-dut.sh \
    > "$HOME/eden-diag/diag-run.log" 2>&1 </dev/null &
sleep 6
echo "nativizer=$(pgrep -cf 'nativizer --fex-debug') sniffer=$(pgrep -cf 'eden-diag/tidsniff')"
date
