#!/usr/bin/env bash
# fetch-lwjgl-arm64.sh -- download LWJGL's linux-arm64 natives for the payload
# directory that nativizer stages ahead of a depot's x86-only jars.
#
#   bin/fetch-lwjgl-arm64.sh [VERSION]      # default: 3.4.1 (Necesse's pin)
#
# Writes swapper/native-overrides/lwjgl/<VERSION>/linux-arm64/ (git-ignored).
# `bin/install-native-overrides.sh` then copies it into
# ~/.local/share/nativizer/native-overrides/, where `nativizer` finds it;
# `NATIVIZER_LWJGL_LIBS=<dir>` overrides the location.
set -euo pipefail

VERSION="${1:-3.4.1}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="$REPO_ROOT/swapper/native-overrides/lwjgl/$VERSION/linux-arm64"
BASE="https://repo1.maven.org/maven2/org/lwjgl"

say() { printf '== %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

command -v curl >/dev/null 2>&1 || die "curl is required (run inside the devcontainer)"
mkdir -p "$DEST"

extract_arm64() {
    local jar="$1" tmp
    tmp="$(mktemp -d)"
    if command -v unzip >/dev/null 2>&1; then
        unzip -q -o "$jar" -d "$tmp"
    elif command -v jar >/dev/null 2>&1; then
        (cd "$tmp" && jar xf "$jar")
    else
        rm -rf "$tmp"
        die "unzip or jar is required"
    fi
    find "$tmp" -path '*linux/arm64/*' -name '*.so' -exec cp -f {} "$DEST"/ \;
    rm -rf "$tmp"
}

for module in lwjgl lwjgl-glfw lwjgl-opengl lwjgl-openal lwjgl-stb; do
    url="$BASE/$module/$VERSION/$module-$VERSION-natives-linux-arm64.jar"
    tmp="$(mktemp)"
    say "download $module natives ($VERSION)"
    curl -fsSL --retry 3 -o "$tmp" "$url" || die "download failed: $url"
    extract_arm64 "$tmp"
    rm -f "$tmp"
done

say "staged into $DEST"
ls -1 "$DEST"
for file in "$DEST"/*.so; do
    [[ -f "$file" ]] || continue
    if command -v file >/dev/null 2>&1; then
        file -b "$file" | grep -q 'ARM aarch64' || die "not an ARM64 ELF: $file"
    fi
done
say "all libraries are ARM64; run bin/install-native-overrides.sh to publish them"
