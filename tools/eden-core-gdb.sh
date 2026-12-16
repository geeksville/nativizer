#!/bin/bash
# Dump every thread's backtrace from an Eden Crafters crash core, using gdb
# with the *device root* as sysroot (a core from the Proton/SteamLinuxRuntime
# mount namespace refers to paths like /run/host/usr/lib64/... which only
# resolve against the real root).
#
# Runs ON the ARM64 device. gdb comes from an aarch64 container (podman, no
# system mutation) unless a system gdb is already present. The container gets
# the device root read-only and ~/eden-diag read-write, so nothing outside that
# directory is touched.
#
#   tools/eden-core-gdb.sh [CORE]        # default: newest core under ~/eden-diag/stack-caps
set -uo pipefail

D=${D:-$HOME/eden-diag}
CORE=${1:-$(ls -t "$D"/stack-caps/*/core.* 2>/dev/null | head -1)}
[ -n "$CORE" ] || { echo "eden-core-gdb: no core found under $D/stack-caps" >&2; exit 2; }
OUT="$D/gdb-all-threads.txt"
IMAGE=${IMAGE:-docker.io/library/fedora:44}
EXE=${EXE:-/var/home/armada/.local/share/Steam/compatibilitytools.d/armada-proton/files/lib/wine/aarch64-unix/wine-preloader}

# gdb commands live in a file, with the core referenced *relative* to $D
# ($D is /eden inside the container), so the same file works in both contexts.
BASEDIR=$(basename "$(dirname "$CORE")")
BASEFILE=$(basename "$CORE")
CMDFILE="$D/gdb-cmds.txt"
cat > "$CMDFILE" <<EOF
set pagination off
set width 0
set height 0
set print frame-arguments none
set sysroot /host
set solib-absolute-prefix /host
set backtrace limit 64
core-file stack-caps/$BASEDIR/$BASEFILE
info threads
thread apply all bt
info proc mappings
info registers
quit
EOF

if command -v gdb >/dev/null 2>&1; then
    echo "eden-core-gdb: using the system gdb"
    (cd "$D" && gdb -q -batch -x "$CMDFILE") > "$OUT" 2>&1
    echo "rc=$?" >> "$OUT"
else
    echo "eden-core-gdb: gdb via $IMAGE (device root mounted read-only at /host)"
    podman run --rm --security-opt label=disable -v /:/host:ro -v "$D:/eden:rw" \
        -w /eden "$IMAGE" bash -c '
            dnf -y install gdb >/dev/null 2>&1 || { echo "dnf install gdb failed"; exit 3; }
            gdb -q -batch -x /eden/gdb-cmds.txt
        ' > "$OUT" 2>&1
    echo "rc=$?" >> "$OUT"
fi

echo "eden-core-gdb: wrote $OUT"
sed -n '1,2p' "$OUT"
grep -c "^#" "$OUT" 2>/dev/null | sed 's/^/frames: /'
