#!/bin/bash
# Capture every thread's stack at the Eden Crafters / freedreno submit-UAF crash.
#
# Runs ON the ARM64 device (see doc/bug-reports/mesa-freedreno-submit-bo-table-uaf.md,
# upstream asked for the stacks of all threads - or at least the two racing:
# the app thread tearing a submit down and the threaded-context worker "gdrv0"
# reading its freed bo-table).
#
# It records text only (KBs); the core stays on the device:
#   baseline.txt          coredumpctl before/after, core file state (present/truncated)
#   run.log               the stock launch (tools/eden-stock-launch.sh)
#   maps.txt              /proc/<pid>/maps of the game process, taken while alive
#   tasks.txt             tid -> comm for every thread of that process, last snapshot
#   coredump-info.txt     systemd's own per-thread backtraces
#   eustack-host.txt      eu-stack --core, host view of the load modules
#   eustack-ns.txt        eu-stack --core run inside the game's mount namespace
#   core.<pid>            the full core (large; not part of the bundle)
#   ns-libgallium.so      the libgallium the game actually mapped (+ its path)
#   mesa-syms.txt         nm -n of the unstripped build, for offset -> name
#   bundle.tgz            the text files + the mapped libgallium
set -uo pipefail

STAMP=$(date +%Y%m%d-%H%M%S)
OUT=${OUT:-$HOME/eden-diag/stack-caps/$STAMP}
EXE=/var/home/armada/.local/share/Steam/compatibilitytools.d/armada-proton/files/lib/wine/aarch64-unix/wine-preloader
SOCK=$(command -v eu-stack || echo /usr/bin/eu-stack)
mkdir -p "$OUT"
log() { echo "[$(date +%T)] $*" | tee -a "$OUT/capture.log"; }

log "output: $OUT"
log "cores before: $(coredumpctl list --no-pager 2>/dev/null | wc -l)"
log "coredump limits: $(systemd-analyze cat-config systemd/coredump.conf 2>/dev/null | grep -E 'SizeMax|Storage' | tr '\n' ' ')"
START=$(date '+%Y-%m-%d %H:%M:%S')

# 1. tid -> comm sniffer (0.5 Hz, names the Mesa/wine/JVM threads after the fact)
setsid nohup "$HOME/eden-diag/tidsniff.sh" >/dev/null 2>&1 </dev/null &

# 2. the game, stock (unfixed) GL stack
setsid nohup timeout -s TERM -k 20 2700 "$HOME/nativizer/run-dut-stock.sh" \
    > "$OUT/run.log" 2>&1 </dev/null &
log "launched stock run, waiting for the game process"

# 3. wait for the JVM/wine process, snapshot what only exists while it is alive
GPID=""
for i in $(seq 1 300); do
    for p in $(pgrep -f DesktopLauncher 2>/dev/null); do
        if [ "$(cat "/proc/$p/comm" 2>/dev/null)" = "java.exe" ]; then GPID=$p; break; fi
    done
    [ -n "$GPID" ] && break
    sleep 1
done
if [ -n "$GPID" ]; then
    log "game process pid=$GPID (comm=$(cat /proc/$GPID/comm))"
else
    log "WARNING: game process never showed up; continuing (play anyway)"
fi

# helper: snapshot maps + per-thread tid/comm (cheap, refreshed on every poll)
snapshot() {
    [ -n "${GPID:-}" ] || return 0
    # Once the process is gone the poll afterwards would truncate the good
    # snapshots to zero bytes: never write after death.
    [ -d "/proc/$GPID" ] || return 0
    sudo cat "/proc/$GPID/maps" > "$OUT/maps.txt" 2>/dev/null
    cp -f "$OUT/maps.txt" "$OUT/maps.last.txt" 2>/dev/null
    : > "$OUT/tasks.txt"
    for t in /proc/$GPID/task/*; do
        [ -d "$t" ] || continue
        [ -r "$t/comm" ] || continue
        echo "$(basename "$t") $(cat "$t/comm" 2>/dev/null)" >> "$OUT/tasks.txt"
    done
    cp -f "$OUT/tasks.txt" "$OUT/tasks.last.txt" 2>/dev/null
    snapshot_lib
}

# Copy the libgallium the game actually mapped - it only exists while the
# process (and its mount namespace) is alive, so this has to happen during the
# run, not after the crash.
snapshot_lib() {
    [ -s "$OUT/ns-libgallium.so" ] && return 0
    local lib
    lib=$(grep -o '/[^ ]*libgallium[^ ]*so$' "$OUT/maps.txt" 2>/dev/null | head -1)
    [ -n "$lib" ] || return 0
    echo "$lib" > "$OUT/mapped-libgallium-path.txt"
    sudo cp -f "/proc/$GPID/root$lib" "$OUT/ns-libgallium.so" 2>/dev/null \
        || sudo cp -f "$lib" "$OUT/ns-libgallium.so" 2>/dev/null
    md5sum "$OUT/ns-libgallium.so" > "$OUT/ns-libgallium.md5" 2>/dev/null
}

# 4. wait for the fatal core dump of that process
ENTRY=""
for i in $(seq 1 560); do       # ~28 min
    snapshot
    ENTRY=$(coredumpctl list --no-pager --since "$START" 2>/dev/null | grep -E 'wine-preloader' | tail -1)
    [ -n "$ENTRY" ] && break
    pgrep -f 'run-dut-stock.sh|DesktopLauncher' >/dev/null 2>&1 || { log "run ended with no core"; break; }
    sleep 3
done

if [ -z "$ENTRY" ]; then
    log "no core dump appeared - nothing to unwind"
    log "cores after: $(coredumpctl list --no-pager 2>/dev/null | wc -l)"
    tar -C "$OUT" -czf "$OUT/bundle.tgz" capture.log run.log maps.txt tasks.txt baseline.txt 2>/dev/null
    exit 1
fi
log "core: $ENTRY"
PID=$(echo "$ENTRY" | awk '{print $5}')
case "$PID" in ''|*[!0-9]*) PID=$(echo "$ENTRY" | awk '{print $6}');; esac
log "pid=$PID"

# 5. everything systemd itself can say (per-thread backtraces)
coredumpctl info --no-pager "$PID" > "$OUT/coredump-info.txt" 2>&1
coredumpctl list --no-pager -n 8 > "$OUT/baseline.txt" 2>&1
sudo coredumpctl dump -o "$OUT/core.$PID" "$PID" > "$OUT/core-dump.txt" 2>&1
ls -la "$OUT/core.$PID" >> "$OUT/core-dump.txt" 2>&1
log "core size: $(stat -c %s "$OUT/core.$PID" 2>/dev/null || echo missing)"

# 6. unwind every thread (host view; then inside the game's mount namespace,
#    which is where the mapped libraries resolve to real files)
"$SOCK" -n 60 -e "$EXE" --core "$OUT/core.$PID" > "$OUT/eustack-host.txt" 2>&1
NS=$(pgrep -f 'steam-launch-wrapper|_v2-entry-point|SteamLaunch' 2>/dev/null | head -1)
if [ -n "${NS:-}" ]; then
    log "namespace carrier pid=$NS"
    sudo nsenter -t "$NS" -m -- "$SOCK" -n 60 -e "$EXE" --core "$OUT/core.$PID" \
        > "$OUT/eustack-ns.txt" 2>&1 || log "ns eu-stack failed (see file)"
else
    log "no namespace carrier alive (see eustack-host.txt)"
fi

# 7. the libgallium the game mapped (for layout comparison) + our symbol table
if [ -n "${GPID:-}" ] && [ -s "$OUT/maps.txt" ]; then
    MAPLIB=$(grep -o '/[^ ]*libgallium[^ ]*\.so$' "$OUT/maps.txt" | head -1)
    if [ -n "$MAPLIB" ]; then
        log "mapped libgallium: $MAPLIB"
        echo "$MAPLIB" > "$OUT/mapped-libgallium-path.txt"
        sudo cp -f "/proc/$GPID/root$MAPLIB" "$OUT/ns-libgallium.so" 2>/dev/null \
            || sudo cp -f "$MAPLIB" "$OUT/ns-libgallium.so" 2>/dev/null
    fi
fi
nm -n --defined-only "$HOME/mesa-fix/libgallium-26.3.1.so" > "$OUT/mesa-syms.txt" 2>&1
grep -c . "$OUT/mesa-syms.txt" > "$OUT/mesa-syms-count.txt"

tar -C "$OUT" -czf "$OUT/bundle.tgz" \
    capture.log run.log baseline.txt maps.txt tasks.txt coredump-info.txt \
    core-dump.txt eustack-host.txt eustack-ns.txt mapped-libgallium-path.txt \
    mesa-syms.txt mesa-syms-count.txt ns-libgallium.so 2>/dev/null
log "done: $OUT (bundle: $OUT/bundle.tgz)"
log "cores after: $(coredumpctl list --no-pager 2>/dev/null | wc -l)"
