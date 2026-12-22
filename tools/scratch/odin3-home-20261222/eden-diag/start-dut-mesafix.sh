#!/bin/bash
# Test the Mesa guard build: run the game with ~/mesa-fix first on LD_LIBRARY_PATH.
set -u
pkill -f "agentjava-errlog"
pkill -f "Eden Crafters/jre/bin/java.exe"
sleep 3
echo "cores_before=$(coredumpctl list 2>/dev/null | wc -l)"
ls -la "$HOME/mesa-fix/" 2>/dev/null | tr -s ' ' | cut -d' ' -f5,9
rm -f "$HOME/eden-diag/probe-out/exitdump-game.txt"
cd "$HOME/nativizer" || exit 1
setsid nohup timeout -s TERM -k 15 1800 ./run-dut-mesafix.sh > "$HOME/eden-diag/mesafix-run.log" 2>&1 </dev/null &
sleep 8
echo "nativizer=$(pgrep -cf 'nativizer --observe')"
date
