#!/usr/bin/env bash
# fetch-report.sh -- copy the last nativizer measurement report from a target.
#
# Use after a game was launched outside tools/target (for example through
# Steam with the `nativizer ... %command%` launch option), where the report is
# only in ~/.local/state/nativizer/measure/ on the device.
#
# usage: fetch-report.sh [--host HOST] [--user USER] DIR
#   HOST defaults to $TARGET_HOST (frame), USER to $TARGET_USER
set -euo pipefail

usage() {
    sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'
}

host="${TARGET_HOST:-frame}"
user="${TARGET_USER:-}"
dest=""
while (($#)); do
    case "$1" in
        --host) host="${2:?--host needs a value}"; shift 2 ;;
        --user) user="${2:?--user needs a value}"; shift 2 ;;
        -h | --help) usage; exit 0 ;;
        -*) echo "fetch-report: unknown option: $1" >&2; usage >&2; exit 2 ;;
        *) dest="$1"; shift ;;
    esac
done
[[ -n "$dest" ]] || { usage >&2; exit 2; }

# shellcheck disable=SC2086
ssh_opts="${TARGET_SSH_OPTS:--o BatchMode=yes -o ConnectTimeout=10 \
-o ControlMaster=auto -o ControlPath=~/.ssh/control-%r@%h:%p -o ControlPersist=120 -T}"
remote="${user:+$user@}$host"

mkdir -p "$dest"
found=0
for file in last-report.json last-report.txt last.csv; do
    # shellcheck disable=SC2086
    if ssh $ssh_opts "$remote" "cat ~/.local/state/nativizer/measure/$file" \
        > "$dest/$file" 2>/dev/null && [[ -s "$dest/$file" ]]; then
        found=1
    else
        rm -f "$dest/$file"
    fi
done
if ((!found)); then
    echo "fetch-report: no measurement report on $remote" >&2
    echo "  (was the game started through nativizer with --measure?)" >&2
    exit 1
fi
echo "$dest/last-report.json"
