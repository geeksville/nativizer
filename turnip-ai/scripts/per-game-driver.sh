#!/usr/bin/env bash
# Set (or clear) the per-game Turnip driver Armada applies before %command%.
# This is the non-interactive form of Armada Control's "Graphics driver" picker.
#
#   turnip-ai/scripts/per-game-driver.sh <appid> user:gungnir   # select a user driver
#   turnip-ai/scripts/per-game-driver.sh <appid> stable         # back to the system default
#   turnip-ai/scripts/per-game-driver.sh <appid> show           # print the current value
#
# Writes games.<appid>.turnipDriver in /etc/armada/game-tweaks.json (root) — the
# same file armada-game-launch reads. Uses sudo only for that write.
set -euo pipefail

APPID=${1:?usage: per-game-driver.sh <appid> <driver|show>}
DRIVER=${2:?usage: per-game-driver.sh <appid> <driver|show>}
CONF=${ARMADA_TWEAKS_CONFIG:-/etc/armada/game-tweaks.json}

[[ "$APPID" =~ ^[0-9]+$ ]] || { echo "per-game-driver: appid must be numeric" >&2; exit 2; }

if [[ "$DRIVER" == show ]]; then
    if command -v armada-game-tweaks >/dev/null; then
        armada-game-tweaks get "games.$APPID.turnipDriver" || echo "null"
    else
        python3 - "$CONF" "$APPID" <<'PY'
import json, sys
try:
    data = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    data = {}
print(json.dumps((data.get("games") or {}).get(sys.argv[2], {}).get("turnipDriver")))
PY
    fi
    exit 0
fi

# Validate a user: driver exists (mirrors armada_turnip.is_arm64_glibc acceptance).
if [[ "$DRIVER" == user:* ]]; then
    name=${DRIVER#user:}
    lib=$HOME/.local/share/armada/turnip/$name/libvulkan_freedreno.so
    [[ -f "$lib" ]] || { echo "per-game-driver: $lib is missing; install it first" >&2; exit 1; }
    grep -aq 'libc.so.6' "$lib" || {
        echo "per-game-driver: $lib is not a glibc build (Armada will reject it)" >&2; exit 1; }
fi

# Merge-write the key without disturbing the rest of the file.
tmp=$(mktemp)
python3 - "$CONF" "$APPID" "$DRIVER" "$tmp" <<'PY'
import json, sys
src, appid, driver, out = sys.argv[1:5]
try:
    data = json.load(open(src))
except (OSError, ValueError):
    data = {}
data.setdefault("global", {})
games = data.setdefault("games", {})
entry = games.setdefault(appid, {})
entry.setdefault("enabled", True)
if driver == "default":
    entry.pop("turnipDriver", None)
else:
    entry["turnipDriver"] = driver
json.dump(data, open(out, "w"), indent=2, sort_keys=True)
open(out, "a").write("\n")
PY
if [[ -w "$CONF" ]]; then
    install -m 0644 "$tmp" "$CONF"
    rm -f "$tmp"
elif sudo -n true 2>/dev/null; then
    sudo install -m 0644 "$tmp" "$CONF"
    rm -f "$tmp"
else
    # /etc/armada/game-tweaks.json is root-owned and this shell has no password.
    keep=${TMPDIR:-/tmp}/armada-game-tweaks.json
    install -m 0644 "$tmp" "$keep"; rm -f "$tmp"
    cat >&2 <<EOF
per-game-driver: cannot write $CONF (root-owned; sudo needs a password here).

Do ONE of these:

  A) Armada UI: Armada Control -> <game> -> Graphics driver -> <the driver label>.

  B) Shell (with your password):
       sudo install -m 0644 $keep $CONF

  C) Inspect the merged file it would write:
       $keep

Desired key: games.$APPID.turnipDriver = "$DRIVER"
EOF
    exit 3
fi
echo "per-game-driver: games.$APPID.turnipDriver = ${DRIVER} in $CONF"
echo "(a running Steam must relaunch the game for armada-game-launch to re-read it)"
