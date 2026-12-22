#!/bin/bash
# Eden crash stack capture v2: kill leftovers, launch the stock game, then keep
# attaching gdb (Debian's, which does not hit the Fedora-16 solib assert on the
# memfd/deleted mappings) until an attempt sticks. The sticking gdb logs every
# thread's backtrace at each SIGSEGV - no core file needed.
set -uo pipefail
D=$HOME/eden-diag
IMAGE=${IMAGE:-localhost/gdbdeb:bookworm}
pkill -f 'run-dut-stock[.]sh' 2>/dev/null
pkill -f 'java[.]exe' 2>/dev/null
pkill -f 'eden-gdb-attach[.]sh' 2>/dev/null
sleep 3
: > "$D/attach-driver8.log"
log() { echo "[$(date +%T)] $*" >> "$D/attach-driver8.log"; }
log "leftovers killed; launching game (image=$IMAGE)"
setsid nohup "$HOME/nativizer/run-dut-stock.sh" > "$D/gdb-run-game6.log" 2>&1 </dev/null &
log "game launched"
for i in $(seq 1 40); do
    log "attach attempt $i"
    IMAGE="$IMAGE" STOPS=40 "$D/eden-gdb-attach.sh" >> "$D/attach-driver8.log" 2>&1
    if grep -q "^=== attached to" "$D/gdb-attach.txt" 2>/dev/null \
       && ! grep -qE "internal-error|Unable to attach|ptrace" "$D/gdb-attach.txt" 2>/dev/null; then
        log "attached on attempt $i"
        break
    fi
    sleep 3
done
sleep 900
log "watchdog finished"
