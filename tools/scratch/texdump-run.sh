#!/bin/bash
# Run NMS and ask the runtime to dump the textures the final composite shader reads (machlator_texdump).
root=$HOME/nms-probe
rm -f "$root/texdump.txt" "$root/texdump.done"
SECS=45 DEBUG=1 VELA=off MACHLATOR_BIN=dev bash "$root/run-nms.sh" > "$root/texdump-run.log" 2>&1 &
runner=$!
sleep 20
stamp=$(ls -1t "$root/runs" | head -1)
printf 'fs:0865f1d3cd65 max=6\n' > "$root/runs/$stamp/machlator_texdump"
echo "texdump asked in $stamp" > "$root/texdump.txt"
wait $runner
grep -a 'TEXDUMP' "$root/runs/$stamp/run.log" | cut -c1-260 | head -60 >> "$root/texdump.txt"
echo done > "$root/texdump.done"
