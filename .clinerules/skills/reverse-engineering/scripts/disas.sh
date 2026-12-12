#!/usr/bin/env bash
# disas.sh -- disassemble one exported symbol from a stripped native library.
#
#   scripts/disas.sh <library.so> <exact-symbol>
#
# Uses radare2 (installed in the devcontainer). For JNI targets the symbols are
# the Java_* exports; use nm -D --defined-only <lib> | grep Java_ to list them.
set -euo pipefail

LIB="${1:?usage: disas.sh <library.so> <exact-symbol>}"
SYM="${2:?usage: disas.sh <library.so> <exact-symbol>}"

command -v r2 >/dev/null 2>&1 || {
    echo "disas.sh: radare2 is missing (apt-get install radare2)" >&2
    exit 1
}
[[ -f "$LIB" ]] || { echo "disas.sh: no such file: $LIB" >&2; exit 1; }

if ! nm -D --defined-only "$LIB" 2>/dev/null | awk '{print $3}' | grep -qxF "$SYM"; then
    echo "disas.sh: '$SYM' is not an exported symbol; candidates:" >&2
    nm -D --defined-only "$LIB" 2>/dev/null | awk '{print $3}' | grep -F "$SYM" | head -20 >&2 ||
        true
    exit 1
fi

exec r2 -q -e scr.color=0 -A -c "s sym.$SYM; pdf" "$LIB"
