#!/bin/bash
# Attach gdb to the running Eden Crafters process and record every thread's
# backtrace at each SIGSEGV - no core file needed (and no 4 GiB truncation
# problem). The fatal Mesa fault shows up as one of the stops, with the
# threaded-context worker's stack intact.
#
# Runs ON the ARM64 device. gdb comes from a *privileged* aarch64 container
# (--pid=host to attach, --security-opt label=disable for SELinux), and
# `set sysroot /proc/<pid>/root` resolves the paths of the game's mount
# namespace (the retail Mesa is mapped as /run/host/usr/lib64/...).
#
#   tools/eden-gdb-attach.sh [PID]      # default: wait for the game's java.exe
set -uo pipefail

D=${D:-$HOME/eden-diag}
IMAGE=${IMAGE:-docker.io/library/fedora:44}
STOPS=${STOPS:-80}
OUT="$D/gdb-attach.txt"
GPID=${1:-}

if [ -z "$GPID" ]; then
    # The right process is the JVM under wine: the one with the retail
    # libgallium mapped (so GL is up) and the most threads (Mesa's "gdrv"
    # worker, JIT threads, ...). Early wine helpers also appear as java.exe and
    # die young, which used to make the attach land on a corpse.
    for _ in $(seq 1 300); do
        best=""; bestn=0
        for p in $(pgrep -f 'AlchemistPGjar|DesktopLauncher' 2>/dev/null); do
            grep -qs libgallium "/proc/$p/maps" 2>/dev/null || continue
            n=$(ls -1 "/proc/$p/task" 2>/dev/null | wc -l)
            if [ "$n" -gt "$bestn" ]; then bestn=$n; best=$p; fi
        done
        if [ -n "$best" ]; then GPID=$best; break; fi
        sleep 1
    done
fi
[ -n "$GPID" ] || { echo "eden-gdb-attach: no game process found" >&2; exit 2; }
echo "eden-gdb-attach: pid=$GPID threads=$(ls -1 "/proc/$GPID/task" 2>/dev/null | wc -l) mappings=$(grep -c libgallium "/proc/$GPID/maps" 2>/dev/null)"

CMDFILE="$D/gdb-attach-cmds.txt"
cat > "$CMDFILE" <<EOF
set pagination off
set width 0
set height 0
set print frame-arguments none
set print thread-events off
set sysroot /proc/$GPID/root
set solib-absolute-prefix /proc/$GPID/root
set backtrace limit 48
handle SIGSEGV stop print pass
attach $GPID
printf "=== attached to %s ===\n", "pid $GPID"
info proc mappings
info threads
set \$n = 0
while \$n < $STOPS
  continue
  printf "=== SIGSEGV stop %d ===\n", \$n
  thread apply all bt
  info registers pc sp
  set \$n = \$n + 1
end
detach
quit
EOF

if command -v gdb >/dev/null 2>&1; then
    echo "eden-gdb-attach: using the system gdb"
    gdb -q -batch -x "$CMDFILE" > "$OUT" 2>&1
else
    echo "eden-gdb-attach: gdb in $IMAGE (--pid=host, root read-only at /host)"
    # Rootful podman: a rootless container has no CAP_SYS_PTRACE, so it cannot
    # attach to a process outside itself.
    sudo podman run --rm --privileged --pid=host --security-opt label=disable \
        -v /:/host:ro -v "$D:/eden:rw" -w /eden "$IMAGE" bash -c '
            command -v gdb >/dev/null 2>&1 || dnf -y install gdb >/dev/null 2>&1 || { echo "no gdb"; exit 3; }
            gdb -q -batch -x /eden/gdb-attach-cmds.txt
        ' > "$OUT" 2>&1
fi

echo "eden-gdb-attach: wrote $OUT ($(grep -c '^#' "$OUT" 2>/dev/null) frames, $(grep -c 'SIGSEGV stop' "$OUT" 2>/dev/null) stops)"
grep -c 'libgallium' "$OUT" 2>/dev/null | sed 's/^/libgallium frames: /'
