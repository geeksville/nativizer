#!/bin/bash
# Experiment 3: Mesa threading ON (default), shader cache DISABLED.
# Clean profile: --observe --measure, agent snapshots every 60s, no FEX logging.
set -u
pkill -f "agentjava-errlog"
pkill -f "Eden Crafters/jre/bin/java.exe"
sleep 3
echo "cores_before=$(coredumpctl list 2>/dev/null | wc -l)"
rm -f "$HOME/eden-diag/probe-out/exitdump-game.txt"
rm -f "$HOME/eden-diag/tidsniff/tasks.txt"
setsid nohup "$HOME/eden-diag/tidsniff3.sh" >/dev/null 2>&1 </dev/null &
cd "$HOME/nativizer" || exit 1
MESA_SHADER_CACHE_DISABLE=true setsid nohup timeout -s TERM -k 15 1800 ./run-dut-clean.sh > "$HOME/eden-diag/cacheoff-run.log" 2>&1 </dev/null &
sleep 6
echo started; date
echo "env_check: MESA_SHADER_CACHE_DISABLE=true, GALLIUM_THREAD unset, nativizer --observe"
