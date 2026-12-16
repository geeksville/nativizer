#!/usr/bin/env bash
# Install a built Turnip driver folder as an Armada *user driver*, so it shows up
# in Armada Control's per-game graphics-driver picker as "user:<name>".
#
#   turnip-ai/scripts/install-armada-driver.sh [SRC_FOLDER] [NAME]
#     SRC_FOLDER  a folder built by build-gungnir-linux.sh (default ~/turnip-ai/out/gungnir)
#     NAME        the user-driver name (default: the source folder's basename)
#
# Installs to ~/.local/share/armada/turnip/<name>/ ; no root, no OS change.
# The library must be ELF64 AArch64 linking libc.so.6 (Armada's armada_turnip
# rejects Android builds up front).
set -euo pipefail

SRC=${1:-$HOME/turnip-ai/out/gungnir}
NAME=${2:-$(basename "$SRC")}
LIB=$(find "$SRC" -name libvulkan_freedreno.so -type f | head -1)
[[ -n "$LIB" ]] || { echo "install-armada-driver: no libvulkan_freedreno.so under $SRC" >&2; exit 2; }

# Same gate armada_turnip.is_arm64_glibc() applies: reject a non-glibc build early.
# (The host has `file`/`grep` but no binutils, so match the DT_NEEDED string directly.)
if ! grep -q 'ELF 64-bit LSB.*ARM aarch64' <<<"$(file "$LIB")"; then
    echo "install-armada-driver: $LIB is not an AArch64 ELF" >&2; exit 1
fi
if ! grep -aq 'libc.so.6' "$LIB"; then
    echo "install-armada-driver: $LIB does not link libc.so.6 (Android build?); Armada would reject it" >&2
    exit 1
fi

DEST=$HOME/.local/share/armada/turnip/$NAME
mkdir -p "$DEST"
install -m 0755 "$LIB" "$DEST/libvulkan_freedreno.so"
# meta.json carries the label/version Armada Control shows; keep name/mesaVersion.
if [[ -f "$SRC/meta.json" ]]; then
    install -m 0644 "$SRC/meta.json" "$DEST/meta.json"
else
    printf '{"name": "%s", "mesaVersion": ""}\n' "$NAME" >"$DEST/meta.json"
fi

# Ask Armada (if installed) what it now sees.
if command -v python3 >/dev/null && [[ -r /usr/lib/armada/armada_turnip.py ]]; then
    echo "install-armada-driver: drivers Armada reports:"
    python3 - <<'PY'
import sys, pathlib
sys.path.insert(0, "/usr/lib/armada")
try:
    import armada_turnip
    for d in armada_turnip.list_drivers(pathlib.Path.home()):
        print(f"  {d['id']:>20}  {d['label']} {d['version']}")
except Exception as exc:  # pragma: no cover - device-only convenience
    print("  (could not import armada_turnip:", exc, ")")
PY
fi
echo "install-armada-driver: installed $NAME -> $DEST"
echo "Next: pick it per game, e.g.  turnip-ai/scripts/per-game-driver.sh <appid> user:$NAME"
