#!/bin/bash
root=$HOME/nms-probe
rm -f "$root/long.txt" "$root/long.done"
SECS=240 DEBUG=1 VELA=off MACHLATOR_BIN=dev MACHLATOR_PERF_DIAG=1 bash "$root/run-nms.sh" > "$root/long-run.log" 2>&1 &
runner=$!
stamp=$(sleep 6; ls -1t "$root/runs" | head -1)
echo "run $stamp" > "$root/long.txt"
wait $runner
grep -a 'Flash probe [0-9]' "$root/runs/$stamp/run.log" | cut -c1-150 >> "$root/long.txt"
grep -a 'Shader stats' "$root/runs/$stamp/run.log" | tail -1 | cut -c1-150 >> "$root/long.txt"
echo done > "$root/long.done"
