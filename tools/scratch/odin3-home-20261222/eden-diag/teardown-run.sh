#!/bin/bash
# Wait for the clean (non-ASAN) rebuild, then launch the game against the teardown-tagged build.
L=/var/home/armada/eden-diag/teardown-run.log
: > "$L"
while ! grep -q TEARDOWN-REBUILD-DONE /var/home/armada/eden-diag/teardown-rebuild.log 2>/dev/null; do sleep 15; done
if grep -q "not found" /var/home/armada/eden-diag/teardown-rebuild.log; then echo "library has missing deps - aborting" >> "$L"; exit 1; fi
sleep 3
rm -f /var/home/armada/eden-trace/fd-teardown.log
echo "launching at $(date +%T) with eden-inst-launch.sh (mesa-teardown)" >> "$L"
cd /var/home/armada || exit 1
setsid nohup /var/home/armada/eden-diag/eden-inst-launch.sh > /var/home/armada/eden-diag/eden-inst4.log 2>&1 </dev/null &
sleep 30
echo "game procs after 30s: $(pgrep -c -f \"[j]ava\")  log bytes: $(stat -c %s /var/home/armada/eden-trace/fd-teardown.log 2>/dev/null || echo none)" >> "$L"
echo TEARDOWN-RUN-STARTED >> "$L"
