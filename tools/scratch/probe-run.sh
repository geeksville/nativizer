#!/bin/bash
# Run NMS under the dev runtime and let the built-in frame probe sample one frame ~22 s in.
root=$HOME/nms-probe
rm -f "$root/probe.txt" "$root/probe.done"
SECS=50 DEBUG=1 VELA=off MACHLATOR_BIN=dev MACHLATOR_PERF_DIAG=1 bash "$root/run-nms.sh" > "$root/probe-run.log" 2>&1 &
runner=$!
sleep 22
stamp=$(ls -1t "$root/runs" | head -1)
printf 'menu (%s)\n' "$stamp" > "$root/runs/$stamp/machlator_probe"
echo "probe asked in $stamp" > "$root/probe.txt"
wait $runner
echo "=== PROBE lines" >> "$root/probe.txt"
grep -a 'PROBE' "$root/runs/$stamp/run.log" | cut -c1-230 | head -60 >> "$root/probe.txt"
echo done > "$root/probe.done"
