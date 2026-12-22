#!/bin/bash
# Record pid + every thread's tid/comm once a second for the game process.
# Read-only (/proc), no ptrace, so it cannot disturb the game or a core dump.
D=/var/home/armada/eden-diag
: > "$D/tidmap.txt"
find_pid() {
    local p m
    for m in /proc/*/maps; do
        grep -qs libgallium "$m" 2>/dev/null || continue
        p=${m#/proc/}; p=${p%/maps}
        grep -qs AlchemistPGjar "/proc/$p/cmdline" 2>/dev/null && { echo "$p"; return; }
    done
}
for i in $(seq 1 3600); do
    p=$(find_pid)
    if [ -n "$p" ]; then
        { echo "== $(date +%T) pid=$p"; for t in /proc/$p/task/*; do echo "${t##*/} $(cat "$t/comm" 2>/dev/null)"; done; } >> "$D/tidmap.txt"
    fi
    sleep 1
done
