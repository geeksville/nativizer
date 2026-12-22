#!/bin/bash
set -u
pkill -f "agentjava-errlog"
pkill -f "Eden Crafters/jre/bin/java.exe"
sleep 3
echo "cores_before=$(coredumpctl list 2>/dev/null | wc -l)"
rm -f "$HOME/eden-diag/probe-out/exitdump-game.txt"
rm -f "$HOME/eden-diag/tidsniff/tasks.txt"
setsid nohup "$HOME/eden-diag/tidsniff3.sh" >/dev/null 2>&1 </dev/null &
setsid nohup "$HOME/eden-diag/maps-sniff.sh" >/dev/null 2>&1 </dev/null &
cd "$HOME/nativizer" || exit 1
GALLIUM_THREAD=0 mesa_glthread=false FEX_TRACE_SMC=1 setsid nohup timeout -s TERM -k 15 900 ./run-dut.sh > "$HOME/eden-diag/gt0-run.log" 2>&1 </dev/null &
sleep 6
echo started; date
