#!/usr/bin/env bash
# provision-java.sh -- install a pinned ARM64 Temurin JRE on the target.
#
# Runs on the device (streamed over ssh by target.sh) or inside the
# devcontainer (TARGET_LOCAL=1). Writes only under
# ~/.local/share/nativizer/runtimes/, which is exactly where nativizer's
# runtime resolver looks first.
#
# usage: provision-java.sh [RELEASE]      (default: 17.0.21.1+2)
#
# Pinned artifacts (Adoptium Temurin 17 GA, aarch64, JRE):
#   jdk-17.0.21.1+2  OpenJDK17U-jre_aarch64_linux_hotspot_17.0.21.1_2.tar.gz
#   SHA-256 ed968eb2cde06ba38c3d957956cab7faced9181aaeebed4904f89e2e6efa8d11
#
# Environment:
#   JRE_URL       override the tarball URL (diagnostics)
#   JRE_SHA256    override the expected checksum
#   JRE_NAME      install directory name (default: temurin-<release>-aarch64)
set -uo pipefail

RELEASE="${1:-17.0.21.1+2}"

case "$RELEASE" in
    17.0.21.1+2)
        URL="https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.21.1%2B2/OpenJDK17U-jre_aarch64_linux_hotspot_17.0.21.1_2.tar.gz"
        SHA256="ed968eb2cde06ba38c3d957956cab7faced9181aaeebed4904f89e2e6efa8d11"
        ;;
    *)
        echo "provision-java: no pinned artifact for release $RELEASE" >&2
        echo "provision-java: add it to tools/target/remote/provision-java.sh" >&2
        exit 2
        ;;
esac
URL="${JRE_URL:-$URL}"
SHA256="${JRE_SHA256:-$SHA256}"
NAME="${JRE_NAME:-temurin-${RELEASE}-aarch64}"

RUNTIMES="$HOME/.local/share/nativizer/runtimes"
DEST="$RUNTIMES/$NAME"
JAVA="$DEST/bin/java"

say() { printf '%-16s %s\n' "$1" "$2"; }

case "$(uname -m)" in
    aarch64 | arm64) ;;
    *)
        echo "provision-java: target is $(uname -m), this artifact is aarch64 only" >&2
        exit 2
        ;;
esac

if [[ -x "$JAVA" ]]; then
    say existing "$JAVA"
    "$JAVA" -version 2>&1 | sed 's/^/  /'
    echo "PROVISION_JAVA_OK=$JAVA"
    exit 0
fi

download() {
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL --retry 3 --connect-timeout 15 -o "$1" "$2"
    elif command -v wget >/dev/null 2>&1; then
        wget -q -T 15 -O "$1" "$2"
    else
        echo "provision-java: neither curl nor wget is available" >&2
        return 1
    fi
}

TMP="$(mktemp -d "${TMPDIR:-/tmp}/nativizer-jre.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
TARBALL="$TMP/jre.tar.gz"

say download "$URL"
if ! download "$TARBALL" "$URL"; then
    echo "provision-java: download failed (is the target online?)" >&2
    exit 1
fi
say size "$(du -h "$TARBALL" | cut -f1)"

if command -v sha256sum >/dev/null 2>&1; then
    ACTUAL="$(sha256sum "$TARBALL" | awk '{print $1}')"
    if [[ "$ACTUAL" != "$SHA256" ]]; then
        echo "provision-java: checksum mismatch" >&2
        echo "  expected $SHA256" >&2
        echo "  actual   $ACTUAL" >&2
        exit 1
    fi
    say checksum "ok ($ACTUAL)"
else
    echo "provision-java: sha256sum missing; skipping checksum verification" >&2
fi

say extract "$DEST"
mkdir -p "$TMP/unpack" "$RUNTIMES"
tar -xzf "$TARBALL" -C "$TMP/unpack" || { echo "provision-java: extract failed" >&2; exit 1; }
ROOT="$(find "$TMP/unpack" -mindepth 1 -maxdepth 1 -type d -print -quit)"
[[ -n "$ROOT" ]] || { echo "provision-java: tarball has no top-level directory" >&2; exit 1; }
rm -rf "$DEST"
mv "$ROOT" "$DEST"

if [[ ! -x "$JAVA" ]]; then
    echo "provision-java: $JAVA is missing after extract" >&2
    exit 1
fi
say installed "$DEST"
"$JAVA" -version 2>&1 | sed 's/^/  /'
echo "PROVISION_JAVA_OK=$JAVA"
