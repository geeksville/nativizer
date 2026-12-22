#!/usr/bin/env bash
# Convenience wrapper: run tools/odin3-backup/odin3_backup.py on odin3 over ssh.
# This is the pre-wipe path (the device still has ssh + tailscale).
# After the flash is wiped, run the copy of odin3_backup.py that lives inside
# the backup directory on the SD card instead - see README.md.
#
#   tools/odin3-backup/odin3-backup.sh backup [--force]
#   tools/odin3-backup/odin3-backup.sh status [--verify]
#   tools/odin3-backup/odin3-backup.sh groups
#   tools/odin3-backup/odin3-backup.sh uninstall --yes
#
# ODIN3_HOST overrides the ssh alias (default: odin3).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOST="${ODIN3_HOST:-odin3}"
REMOTE="/tmp/odin3_backup.py"
SSH_OPTS=(-o BatchMode=yes -o ControlMaster=auto -o ControlPath="$HOME/.ssh/control-%r@%h:%p"
          -o ControlPersist=120)

scp -q "${SSH_OPTS[@]}" "$HERE/odin3_backup.py" "$HOST:$REMOTE"
args=()
for a in "$@"; do args+=("$(printf '%q' "$a")"); done
exec ssh "${SSH_OPTS[@]}" "$HOST" "sudo -n python3 $REMOTE ${args[*]:-}"
