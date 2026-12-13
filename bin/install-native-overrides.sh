#!/usr/bin/env bash
# install-native-overrides.sh -- install nativizer's ARM64 native payloads into
# the per-user data directory. The launcher also searches its repo/build tree,
# but a binary copied to ~/.local/bin needs this one-time copy.
#
# Usage: bin/install-native-overrides.sh [--dry-run]
set -euo pipefail

ROOT="$(readlink -f "$(dirname "${BASH_SOURCE[0]}")/..")"
SRC="$ROOT/swapper/native-overrides"
PAYLOADS="$ROOT/swapper/payloads"
DEST="${XDG_DATA_HOME:-$HOME/.local/share}/nativizer/native-overrides"
PAYLOAD_DEST="${XDG_DATA_HOME:-$HOME/.local/share}/nativizer/payloads"
DRY_RUN=0

case "${1:-}" in
  --dry-run) DRY_RUN=1 ;;
  -h|--help) awk 'NR==1{next} /^#/{sub(/^# ?/,""); print; next} {exit}' "$0"; exit 0 ;;
  "") ;;
  *) echo "unknown argument: $1" >&2; exit 2 ;;
esac

[[ -d "$SRC" || -d "$PAYLOADS" ]] || { echo "error: missing $SRC and $PAYLOADS" >&2; exit 1; }
if (( DRY_RUN )); then
  printf 'would copy %s -> %s\n' "$SRC" "$DEST"
  printf 'would copy %s -> %s\n' "$PAYLOADS" "$PAYLOAD_DEST"
  exit 0
fi
if [[ -d "$SRC" ]]; then
  install -d "$DEST"
  cp -a "$SRC/." "$DEST/"
  printf 'installed native overrides: %s\n' "$DEST"
fi
if [[ -d "$PAYLOADS" ]]; then
  install -d "$PAYLOAD_DEST"
  cp -a "$PAYLOADS/." "$PAYLOAD_DEST/"
  printf 'installed payloads: %s\n' "$PAYLOAD_DEST"
fi
