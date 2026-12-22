#!/bin/bash
# Kill leftovers, launch the stock game, then keep attaching gdb to the
# JVM-under-wine until an attempt really sticks (retail libgallium mapped).
# The successful gdb stays attached and logs every thread's backtrace at each
# SIGSEGV - no core file involved.
set -uo pipefail
D=$HOME/eden-diag
pkill -f 'run-dut-stock[.]sh' 2>/dev/null
pkill -f 'java[.]exe' 2>/dev/null
sleep 3
: > "$D/attach-driver7.log"
log() { echo "[$(date +%T)] $*" >> "$D/attach-driver7.log"; }
log "leftovers killed; launching game"
setsid nohup "$HOME/nativizer/run-dut-stock.sh" > "$D/gdb-run-game5.log" 2>&1 </dev/null &
log "game launched"
for i in $(seq 1 40); do
    log "attach attempt $i"
    IMAGE=localhost/gdb:44 STOPS=40 "$D/eden-gdb-attach.sh" >> "$D/attach-driver7.log" 2>&1
    if grep -q "^=== attached to" "$D/gdb-attach.txt" 2>/dev/null \
       && ! grep -qE "internal-error|Unable to attach" "$D/gdb-attach.txt" 2>/dev/null; then
        log "attached on attempt $i"
        break
    fi
    sleep 3
done
sleep 900
log "watchdog finished"
