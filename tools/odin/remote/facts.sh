#!/usr/bin/env bash
# facts.sh -- environment report from a test target.
#
# Runs on the device (streamed over ssh by odin.sh) or inside the devcontainer
# (ODIN_LOCAL=1). Read-only: never modifies the Steam install.
set -uo pipefail

say() { printf '%-24s %s\n' "$1" "$2"; }
have() { command -v "$1" >/dev/null 2>&1; }

say hostname "$(uname -n)"
say kernel "$(uname -r)"
say machine "$(uname -m)"
if [[ -r /etc/os-release ]]; then
    # shellcheck disable=SC1091
    say os "$( . /etc/os-release; printf '%s' "${PRETTY_NAME:-unknown}" )"
fi
say session-type "${XDG_SESSION_TYPE:-<unset>}"
say display "${DISPLAY:-<unset>}"
say wayland-display "${WAYLAND_DISPLAY:-<unset>}"
say gamescope-display "${GAMESCOPE_WAYLAND_DISPLAY:-<unset>}"
say ld-preload "${LD_PRELOAD:-<unset>}"

say java-path "$(command -v java || echo '<missing>')"
if have java; then
    while IFS= read -r line; do say "java-version" "$line"; done < <(java -version 2>&1)
fi
say rsync "$(command -v rsync || echo '<missing>')"
say drm-info "$(command -v drm_info || echo '<missing>')"
say gamescope "$(command -v gamescope || echo '<missing>')"
say mangoapp "$(command -v mangoapp || echo '<missing>')"
say bwrap "$(command -v bwrap || echo '<missing>')"
say drm-nodes "$(ls /dev/dri 2>/dev/null | tr '\n' ' ' || echo '<none>')"
say mesa-vars "MESA_LOADER_DRIVER_OVERRIDE=${MESA_LOADER_DRIVER_OVERRIDE:-<unset>} TU_DEBUG=${TU_DEBUG:-<unset>}"

steam_root=""
for candidate in \
    "$HOME/.steam/steam" \
    "$HOME/.local/share/Steam" \
    "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam"; do
    if [[ -f "$candidate/steamapps/libraryfolders.vdf" ]]; then
        steam_root="$candidate"
        break
    fi
done
say steam-root "${steam_root:-<not found>}"
say sdk64 "$(readlink -f "$HOME/.steam/sdk64" 2>/dev/null || echo '<absent>')"
say sdkarm64 "$(readlink -f "$HOME/.steam/sdkarm64" 2>/dev/null || echo '<absent>')"

if [[ -n "$steam_root" ]]; then
    while IFS= read -r lib; do
        [[ -f "$lib/steamapps/appmanifest_1169040.acf" ]] || continue
        acf="$lib/steamapps/appmanifest_1169040.acf"
        installdir="$(sed -n 's/^[[:space:]]*"installdir"[[:space:]]*"\([^"]*\)".*/\1/p' "$acf" | head -n1)"
        buildid="$(sed -n 's/^[[:space:]]*"buildid"[[:space:]]*"\([^"]*\)".*/\1/p' "$acf" | head -n1)"
        game="$lib/steamapps/common/$installdir"
        say necesse-acf "$acf"
        say necesse-dir "$game"
        say necesse-buildid "${buildid:-?}"
        if [[ -x "$game/jre/bin/java" ]]; then
            while IFS= read -r line; do say "depot-java" "$line"; done \
                < <("$game/jre/bin/java" -version 2>&1)
        fi
        if have file && [[ -f "$game/jre/bin/java" ]]; then
            say depot-java-elf "$(file -b "$game/jre/bin/java" | cut -c1-60)"
        fi
        if [[ -f "$game/lib/steamworks4j-1.10.2-FAIR.jar" ]]; then
            say steamworks4j "present"
        else
            say steamworks4j "missing"
        fi
        break
    done < <({ printf '%s\n' "$steam_root"; \
        sed -n 's/^[[:space:]]*"path"[[:space:]]*"\([^"]*\)".*/\1/p' \
            "$steam_root/steamapps/libraryfolders.vdf"; } | awk 'NF && !seen[$0]++')
fi

say state-dir "$HOME/.local/state/nativizer/necesse-sim"
say work-dir-exists "$( [[ -d "$HOME/nativizer" ]] && echo yes || echo no )"
echo FACTS_DONE
