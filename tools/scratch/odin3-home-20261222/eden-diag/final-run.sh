#!/bin/bash
# Launch the stock game and attach gdb (Debian, rootful container) once GL is up.
# Exactly one tracer: nothing else may ptrace the process or the attach fails
# with "already traced by". The successful gdb stays attached and logs every
# thread's backtrace at each SIGSEGV, so the fatal fault is in the log.
set -uo pipefail
D=/var/home/armada/eden-diag
pkill -f 'run-dut-stock[.]sh' 2>/dev/null
pkill -f 'java[.]exe' 2>/dev/null
sleep 3
find_pid() {
    local p n best="" bestn=0 m
    for m in /proc/*/maps; do
        p=${m#/proc/}; p=${p%/maps}
        grep -qs libgallium "$m" 2>/dev/null || continue
        [ "$(cat "/proc/$p/comm" 2>/dev/null)" = java.exe ] || continue
        n=$(ls -1 "/proc/$p/task" 2>/dev/null | wc -l)
        if [ "$n" -gt "$bestn" ]; then bestn=$n; best=$p; fi
    done
    echo "$best"
}
setsid nohup "$HOME/nativizer/run-dut-stock.sh" > "$D/final-run.log" 2>&1 </dev/null &
P=""
for i in $(seq 1 240); do P=$(find_pid); [ -n "$P" ] && break; sleep 1; done
echo "final-run: game pid=$P threads=$(ls -1 "/proc/$P/task" 2>/dev/null | wc -l) at $(date +%T)" > "$D/final-run.status"
[ -n "$P" ] && IMAGE=localhost/gdbdeb:bookworm STOPS=600 "$D/eden-gdb-attach.sh" "$P" >> "$D/attach-final.log" 2>&1
echo "final-run: gdb done at $(date +%T)" >> "$D/final-run.status"
