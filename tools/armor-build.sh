#!/usr/bin/env bash
# Build Armor (submodule armor/, fork github.com/geeksville/armor) from the repo
# devcontainer for odin3 (aarch64 Linux):
#   armor-linux          static-PIE aarch64-unknown-linux-musl ELF runner
#   libarm64ecarmor.dll  standalone Wine ARM64EC CPU DLL (drop-in for libarm64ecfex.dll)
#   libwow64armor.dll    standalone Wine WoW64 CPU DLL   (drop-in for libwow64fex.dll)
#
# Output: artifacts/armor-build/<short-sha>/ with the three files, their .sha256
# and build-info.json (commit, toolchain, sha256s). See doc/plans/armor.md.
#
# Prereqs in the devcontainer:
#   rustup toolchain 1.99.1 (rust-toolchain.toml) + targets aarch64-unknown-linux-musl,
#     aarch64-pc-windows-msvc, arm64ec-pc-windows-msvc
#   clang and llvm-objdump (ARM64EC LoadConfig object + PE import checks)
#     sudo apt-get install -y clang llvm
#
# Usage: tools/armor-build.sh [--no-linux] [--no-wow64] [--no-arm64ec]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$REPO_ROOT/armor"

build_linux=1
build_wow64=1
build_arm64ec=1
for arg in "$@"; do
    case "$arg" in
        --no-linux) build_linux=0 ;;
        --no-wow64) build_wow64=0 ;;
        --no-arm64ec) build_arm64ec=0 ;;
        *) echo "armor-build.sh: unknown option $arg" >&2; exit 2 ;;
    esac
done

if [[ ! -f "$SRC/Cargo.toml" ]]; then
    echo "armor-build.sh: submodule armor/ is missing (git submodule update --init armor)" >&2
    exit 1
fi

SHA_SHORT="$(git -C "$SRC" rev-parse --short=12 HEAD)"
SHA_FULL="$(git -C "$SRC" rev-parse HEAD)"
OUT="$REPO_ROOT/artifacts/armor-build/$SHA_SHORT"
mkdir -p "$OUT"

echo "== armor $SHA_SHORT ($OUT)"
echo "== rustc: $(rustc --version)"
echo "== rust-toolchain: $(tr '\n' ' ' < "$SRC/rust-toolchain.toml")"

if [[ "$build_linux" == 1 ]]; then
    echo "== building armor-linux"
    "$SRC/crates/armor-linux/build.sh" "$OUT/armor-linux"
fi
if [[ "$build_wow64" == 1 ]]; then
    echo "== building libwow64armor.dll"
    "$SRC/crates/armor-wow64/build.sh" --standalone "$OUT/libwow64armor.dll"
fi
if [[ "$build_arm64ec" == 1 ]]; then
    echo "== building libarm64ecarmor.dll"
    "$SRC/tools/build-armor-dll.sh" --standalone "$OUT/libarm64ecarmor.dll"
fi

# Hash everything and write build-info.json.
(
    cd "$OUT"
    sha256sum armor-linux libarm64ecarmor.dll libwow64armor.dll 2>/dev/null > SHA256SUMS || true
)
python3 - "$OUT" "$SHA_FULL" "$SHA_SHORT" <<'PY'
import datetime
import hashlib
import json
import pathlib
import sys

out = pathlib.Path(sys.argv[1])
files = {}
for name in ("armor-linux", "libarm64ecarmor.dll", "libwow64armor.dll"):
    p = out / name
    if p.is_file():
        files[name] = {
            "size": p.stat().st_size,
            "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
        }
info = {
    "repo": "https://github.com/geeksville/armor",
    "commit": sys.argv[2],
    "short": sys.argv[3],
    "built": datetime.datetime.now(datetime.timezone.utc)
    .replace(microsecond=0)
    .isoformat()
    .replace("+00:00", "Z"),
    "files": files,
}
(out / "build-info.json").write_text(json.dumps(info, indent=2) + "\n")
print(json.dumps(info, indent=2))
PY
