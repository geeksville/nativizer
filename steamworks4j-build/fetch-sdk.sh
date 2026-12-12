#!/usr/bin/env bash
# fetch-sdk.sh -- fetch Valve's Steamworks SDK redistributables for linuxarm64.
#
# Valve's SDK download needs a partner login, so this uses the publicly mirrored
# CI packaging of the official SDK zip (julianxhokaxhiu/SteamworksSDKCI). Only
# build inputs are downloaded; nothing here is committed or redistributed.
#
#   steamworks4j-build/fetch-sdk.sh [VERSION]     # default 1.64
#
# Output: artifacts/steamworks-sdk/<VERSION>/{include/steam,lib/steam}
#         (or STEAMWORKS_SDK_DIR if set).
set -euo pipefail

VERSION="${1:-1.64}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${STEAMWORKS_SDK_DIR:-$ROOT/artifacts/steamworks-sdk/$VERSION}"

say() { printf '== %s\n' "$*"; }
die() { printf 'fetch-sdk: %s\n' "$*" >&2; exit 1; }

if [[ -f "$DEST/include/steam/steam_api.h" && -f "$DEST/lib/steam/libsteam_api.so" ]]; then
    say "SDK already present: $DEST"
    exit 0
fi

# The CI project tags releases as "1.64" and names assets "…-v1.64.0_arm64.zip".
URL="${STEAMWORKS_SDK_URL:-https://github.com/julianxhokaxhiu/SteamworksSDKCI/releases/download/${VERSION}/SteamworksSDK-v${VERSION}.0_arm64.zip}"
command -v curl >/dev/null 2>&1 || die "curl is required"
command -v unzip >/dev/null 2>&1 || die "unzip is required"

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
say "downloading $URL"
curl -fsSL --retry 3 --connect-timeout 20 -o "$tmp/sdk.zip" "$URL" ||
    die "download failed (set STEAMWORKS_SDK_URL to override)"

mkdir -p "$DEST"
# The zip uses Windows separators; unzip warns but extracts the tree correctly.
unzip -q -o "$tmp/sdk.zip" -d "$DEST" 2>/dev/null || true

[[ -f "$DEST/include/steam/steam_api.h" ]] || die "steam_api.h missing in the payload"
[[ -f "$DEST/lib/steam/libsteam_api.so" ]] || die "libsteam_api.so missing in the payload"
case "$(file -b "$DEST/lib/steam/libsteam_api.so")" in
    *AArch64* | *aarch64*) ;;
    *) die "libsteam_api.so is not aarch64" ;;
esac
say "SDK $VERSION ready: $DEST"
