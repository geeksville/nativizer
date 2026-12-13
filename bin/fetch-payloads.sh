#!/usr/bin/env bash
# fetch-payloads.sh -- download the native/class payloads nativizer stages.
#
#   bin/fetch-payloads.sh [arm64|x64|both]     # default: both
#
# Output: swapper/payloads/<name>/<version>/linux-<arch>/
#
# Payloads are install-time data: the launcher never downloads anything at
# launch. `bin/install-native-overrides.sh` copies this tree (and the built
# Steamworks pairs) into ~/.local/share/nativizer/payloads/.
set -euo pipefail

ROOT="$(readlink -f "$(dirname "${BASH_SOURCE[0]}")/..")"
DEST="$ROOT/swapper/payloads"
WHICH="${1:-both}"
MAVEN="https://repo1.maven.org/maven2"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

say() { printf '== %s\n' "$*"; }
die() { printf 'fetch-payloads: %s\n' "$*" >&2; exit 1; }

command -v curl >/dev/null 2>&1 || die "curl is required (run inside the devcontainer)"
command -v unzip >/dev/null 2>&1 || die "unzip is required"

case "$WHICH" in
    both) ARCHES="arm64 x64" ;;
    arm64|x64) ARCHES="$WHICH" ;;
    *) die "expected arm64, x64 or both" ;;

esac

fetch() {
    local url="$1" dest="$2"
    if [[ -f "$dest" ]]; then return 0; fi
    say "download $(basename "$dest")"
    curl -fsSL --retry 3 -o "$dest.tmp" "$url" || die "download failed: $url"
    mv "$dest.tmp" "$dest"
}

# Extract matching entries into a directory, flattening paths.
extract() {
    local jar="$1" pattern="$2" dest="$3"
    mkdir -p "$dest"
    unzip -o -j "$jar" "$pattern" -d "$dest" >/dev/null || true
}

lwjgl_modules() {
    local version="$1"
    printf '%s\n' lwjgl lwjgl-glfw lwjgl-opengl lwjgl-openal lwjgl-stb
    if [[ "$version" == 3.3.3 ]]; then
        printf '%s\n' lwjgl-meshoptimizer lwjgl-assimp lwjgl-jemalloc
    fi
}

for arch in $ARCHES; do
    case "$arch" in
        arm64) lwjgl_suffix=linux-arm64; libgdx_name=libgdxarm64.so; freetype_name=libgdx-freetypearm64.so ;;
        x64) lwjgl_suffix=linux; libgdx_name=libgdx64.so; freetype_name=libgdx-freetype64.so ;;
    esac
    for version in 3.4.1 3.3.3; do
        dir="$DEST/lwjgl/$version/linux-$arch"
        for module in $(lwjgl_modules "$version"); do
            jar="$TMP/$module-$version-$arch.jar"
            classifier="natives-$lwjgl_suffix"
            fetch "$MAVEN/org/lwjgl/$module/$version/$module-$version-$classifier.jar" "$jar"
            extract "$jar" "*/$arch/*.so" "$dir"
        done
        find "$dir" -name '*.so' -print -quit | grep -q . || die "no LWJGL natives in $dir"
        (cd "$dir" && sha256sum ./*.so > SHA256SUMS)
    done

    gdx_dir="$DEST/libgdx/1.12.1/linux-$arch"
    fetch "$MAVEN/com/badlogicgames/gdx/gdx-platform/1.12.1/gdx-platform-1.12.1-natives-desktop.jar" \
        "$TMP/gdx-platform.jar"
    extract "$TMP/gdx-platform.jar" "$libgdx_name" "$gdx_dir"
    fetch "$MAVEN/com/badlogicgames/gdx/gdx-freetype-platform/1.12.1/gdx-freetype-platform-1.12.1-natives-desktop.jar" \
        "$TMP/gdx-freetype-platform.jar"
    extract "$TMP/gdx-freetype-platform.jar" "$freetype_name" "$gdx_dir"
    (cd "$gdx_dir" && sha256sum ./*.so > SHA256SUMS)

    gdx_jar="$TMP/gdx-1.12.1.jar"
    fetch "$MAVEN/com/badlogicgames/gdx/gdx/1.12.1/gdx-1.12.1.jar" "$gdx_jar"
    shadow="$DEST/libgdx-matrix4-shadow/1.12.1/linux-$arch"
    mkdir -p "$shadow/com/badlogic/gdx/math"
    unzip -o -j "$gdx_jar" com/badlogic/gdx/math/Matrix4.class -d "$shadow/com/badlogic/gdx/math" >/dev/null
    (cd "$shadow" && sha256sum com/badlogic/gdx/math/Matrix4.class > SHA256SUMS)

done

say "verifying ELF architectures"
for lib in "$DEST"/lwjgl/*/linux-*/*.so "$DEST"/libgdx/*/linux-*/*.so; do
    [[ -f "$lib" ]] || continue
    case "$lib" in
        */linux-arm64/*) want=aarch64 ;;
        */linux-x64/*) want=x86-64 ;;
        *) continue ;;
    esac
    file -b "$lib" | grep -qi "$want" || die "wrong architecture: $lib"
done

say "payloads ready under $DEST"
find "$DEST" -name SHA256SUMS | sort
