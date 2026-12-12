#!/usr/bin/env bash
# install-steam.sh -- install the Steam client into this devcontainer on demand.
#
# Steam is deliberately *not* baked into the devcontainer image:
#   * it pulls ~200 MB of 32-bit libraries plus the 32-bit Mesa/Vulkan drivers,
#   * the client self-updates another ~500 MB into the container home,
#   * and it needs an interactive login (Steam Guard).
# The image stays lean; run this only when you want to exercise the real
# Steamworks path on Intel.
#
# The script is idempotent and needs passwordless sudo (the devcontainer
# `vscode` user has it). It also links /usr/local/bin/steam because Ubuntu's
# launcher lives in /usr/games, which is not on PATH here.
#
# After it finishes:
#   steam                 # first run downloads the client and shows the login
#                         # window on the host display; log in once
#   steam -shutdown       # stop it when done
#
# ~/.steam/sdk64/steamclient.so (created by the client) is what the FAIR JNI
# loads for Steamworks tests. Steam state lives in the container home, so a
# container rebuild starts over: re-run this script and log in again.

set -euo pipefail

SUDO=""
if [[ $EUID -ne 0 ]]; then
    command -v sudo >/dev/null 2>&1 || {
        echo "install-steam: need root or sudo" >&2
        exit 1
    }
    SUDO="sudo"
fi

say() { printf '== %s\n' "$*"; }

say "Steam client for the nativizer devcontainer"

if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
    echo "warning: DISPLAY/WAYLAND_DISPLAY are unset; the install will work," >&2
    echo "         but launching the client needs the host GUI session." >&2
fi

# steam-installer is amd64/multiverse and pulls steam-libs-i386, so the i386
# foreign architecture has to be enabled first.
if ! dpkg --print-foreign-architectures | grep -qx i386; then
    say "enabling the i386 architecture"
    $SUDO dpkg --add-architecture i386
fi

say "refreshing package lists"
$SUDO apt-get update -qq

if dpkg -s steam-installer >/dev/null 2>&1; then
    say "steam-installer is already installed"
else
    say "installing steam-installer (32-bit Steam libs + Mesa/Vulkan i386 drivers)"
    $SUDO DEBIAN_FRONTEND=noninteractive apt-get install -y steam-installer
fi

# Ubuntu ships the launcher as /usr/games/steam; expose it on PATH.
if [[ ! -e /usr/local/bin/steam ]]; then
    say "linking /usr/local/bin/steam -> /usr/games/steam"
    $SUDO ln -s /usr/games/steam /usr/local/bin/steam
fi

say "ready: $(command -v steam 2>/dev/null || echo /usr/games/steam)"

cat <<'EOF'

Next:
  steam             # first run downloads the client and shows the login window
  steam -shutdown   # stop the client when you are done

Log in once (Steam Guard included). Steamworks tests need the client running
and logged in. The client lives in ~/.steam inside the container home, so a
container rebuild discards it -- re-run this script and log in again.
EOF
