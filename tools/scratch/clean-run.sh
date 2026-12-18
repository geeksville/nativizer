#!/bin/bash
# 4 minutes, perf diagnostics only: no probe / texdump / skip files.
root=$HOME/nms-probe
rm -f "$root/clean.txt" "$root/clean.done"
SECS=240 DEBUG=1 VELA=off MACHLATOR_BIN=dev MACHLATOR_PERF_DIAG=1 bash "$root/run-nms.sh" > "$root/clean-run.log" 2>&1
stamp=$(ls -1t "$root/runs" | head -1)
{ grep -a 'Flash probe [0-9]' "$root/runs/$stamp/run.log" | sed 's/.*Flash probe/Flash probe/' | cut -c1-95
  grep -a 'Frame pacing' "$root/runs/$stamp/run.log" | sed 's/.*Frame pacing/Frame pacing/' | cut -c1-95
} > "$root/clean.txt"
echo "$stamp" >> "$root/clean.txt"
echo done > "$root/clean.done"
