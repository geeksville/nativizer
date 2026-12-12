#!/usr/bin/env bash
# run-sim.sh -- run necesse-sim on the target.
#
# Invoked by odin.sh (streamed over ssh, or run directly in the devcontainer
# for ODIN_LOCAL=1).
# Does the target-specific part: pick the JVM, sanitize the environment,
# optionally pre-populate the LWJGL extraction dir with ARM64 natives, run the
# sim under a timeout, and leave the logs in <dist>/last-run/.
#
# usage: run-sim.sh <dist-dir> <timeout-seconds> [sim args...]
#
# Environment:
#   SIM_JAVA            java binary (default: the provisioned runtime, then `java`)
#   SIM_RUNTIME         runtimes|system|depot (depot = <SIM_DEPOT>/jre/bin/java)
#   SIM_DEPOT           Necesse install dir (auto-detected if unset)
#   SIM_MODE            standalone|depot (depot adds <SIM_DEPOT>/lib/*.jar to -cp)
#   SIM_EXTRA_CP        extra classpath entries
#   SIM_PREEXTRACT      dir of .so files copied into the LWJGL extraction dir
#   SIM_LWJGL_VERSION   extraction dir version component (default: 3.4.1+2)
#   SIM_KEEP_LD_PRELOAD 1 = do not unset LD_PRELOAD
#   SIM_STATE_DIR       sim state dir (default: ~/.local/state/nativizer/necesse-sim)
#   SIM_JAVA_OPTS       extra JVM options (word-split)
#   SIM_STEAM=1         export SteamAppId/SteamGameId/SteamClientLaunch
#   SIM_DISPLAY         DISPLAY to export (e.g. :1 on the Steam Frame)
#   SIM_XDG_RUNTIME_DIR XDG_RUNTIME_DIR to export (gamescope, audio, Steam)
#   SIM_NATIVIZER       run the sim through this nativizer binary
#   SIM_NATIVIZER_ARGS  its flags (word-split), e.g. "--measure --observe"
set -uo pipefail

DIST="${1:?usage: run-sim.sh <dist-dir> <timeout> [sim args...]}"
shift
TIMEOUT="${1:?usage: run-sim.sh <dist-dir> <timeout> [sim args...]}"
shift || true
SIM_ARGS=("$@")

# target.sh passes paths like ~/nativizer/... literally over ssh.
# shellcheck disable=SC2088
case "$DIST" in
    "~/"*) DIST="$HOME/${DIST#\~/}" ;;
esac
DIST="$(cd "$DIST" 2>/dev/null && pwd)" || {
    echo "run-sim: dist dir not found -- deploy first" >&2
    exit 2
}
[[ -d "$DIST/lib" ]] || {
    echo "run-sim: $DIST/lib is missing -- deploy first" >&2
    exit 2
}

RUN_DIR="$DIST/last-run"
STATE_DIR="${SIM_STATE_DIR:-$HOME/.local/state/nativizer/necesse-sim}"
mkdir -p "$RUN_DIR" "$STATE_DIR"
rm -f "$RUN_DIR/console.log" "$RUN_DIR/exit-code" "$RUN_DIR/result.json" "$RUN_DIR/latest.log"

find_depot() {
    if [[ -n "${SIM_DEPOT:-}" ]]; then
        printf '%s\n' "$SIM_DEPOT"
        return 0
    fi
    local root lib
    for root in "$HOME/.steam/steam" "$HOME/.local/share/Steam" \
        "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam"; do
        [[ -f "$root/steamapps/libraryfolders.vdf" ]] || continue
        while IFS= read -r lib; do
            if [[ -f "$lib/steamapps/appmanifest_1169040.acf" ]]; then
                local installdir
                installdir="$(sed -n 's/^[[:space:]]*"installdir"[[:space:]]*"\([^"]*\)".*/\1/p' \
                    "$lib/steamapps/appmanifest_1169040.acf" | head -n1)"
                if [[ -d "$lib/steamapps/common/$installdir" ]]; then
                    printf '%s\n' "$lib/steamapps/common/$installdir"
                    return 0
                fi
            fi
        done < <({ printf '%s\n' "$root"; \
            sed -n 's/^[[:space:]]*"path"[[:space:]]*"\([^"]*\)".*/\1/p' \
                "$root/steamapps/libraryfolders.vdf"; } | awk 'NF && !seen[$0]++')
    done
    return 1
}

DEPOT="$(find_depot || true)"
provisioned_java() {
    local candidate
    for candidate in "$HOME"/.local/share/nativizer/runtimes/*/bin/java; do
        [[ -x "$candidate" ]] && printf '%s\n' "$candidate"
    done | sort | tail -n1
}
JAVA="${SIM_JAVA:-}"
if [[ -z "$JAVA" ]]; then
    case "${SIM_RUNTIME:-runtimes}" in
        depot)
            [[ -n "$DEPOT" ]] || { echo "run-sim: SIM_RUNTIME=depot but no Necesse install found" >&2; exit 2; }
            JAVA="$DEPOT/jre/bin/java"
            ;;
        system | runtimes)
            JAVA="$(provisioned_java)"
            if [[ -z "$JAVA" ]]; then
                if [[ "${SIM_RUNTIME:-runtimes}" == "system" ]]; then
                    JAVA="java"
                else
                    JAVA="$(command -v java || echo java)"
                fi
            fi
            ;;
        *)
            echo "run-sim: SIM_RUNTIME must be runtimes|system|depot" >&2
            exit 2
            ;;
    esac
fi
[[ -n "${SIM_DISPLAY:-}" ]] && export DISPLAY="$SIM_DISPLAY"
[[ -n "${SIM_XDG_RUNTIME_DIR:-}" ]] && export XDG_RUNTIME_DIR="$SIM_XDG_RUNTIME_DIR"
if [[ "${SIM_STEAM:-0}" == "1" ]]; then
    export SteamAppId="${SteamAppId:-1169040}"
    export SteamGameId="${SteamGameId:-1169040}"
    export SteamClientLaunch=1
    export SteamOverlayGameId="${SteamOverlayGameId:-$SteamAppId}"
fi
if ! command -v "$JAVA" >/dev/null 2>&1 && [[ ! -x "$JAVA" ]]; then
    echo "run-sim: java not found: $JAVA" >&2
    exit 2
fi

CP="$DIST/lib/*"
if [[ "${SIM_MODE:-standalone}" == "depot" ]]; then
    [[ -n "$DEPOT" ]] || { echo "run-sim: SIM_MODE=depot but no Necesse install found" >&2; exit 2; }
    CP="$CP:$DEPOT/lib/*"
fi
[[ -n "${SIM_EXTRA_CP:-}" ]] && CP="$CP:$SIM_EXTRA_CP"

if [[ "${SIM_KEEP_LD_PRELOAD:-0}" != "1" ]]; then
    unset LD_PRELOAD
fi
unset LD_LIBRARY_PATH

arch_dir() {
    case "$(uname -m)" in
        x86_64 | amd64) echo x64 ;;
        aarch64 | arm64) echo arm64 ;;
        *) uname -m ;;
    esac
}
LWJGL_ARCH="$(arch_dir)"

if [[ -n "${SIM_PREEXTRACT:-}" ]]; then
    [[ -d "$SIM_PREEXTRACT" ]] || { echo "run-sim: SIM_PREEXTRACT=$SIM_PREEXTRACT is not a dir" >&2; exit 2; }
    EXTRACT_DIR="${TMPDIR:-/tmp}/lwjgl_${USER}/${SIM_LWJGL_VERSION:-3.4.1+2}/$LWJGL_ARCH"
    mkdir -p "$EXTRACT_DIR"
    cp -f "$SIM_PREEXTRACT"/*.so "$EXTRACT_DIR"/ 2>/dev/null || true
    echo "pre-extracted natives into $EXTRACT_DIR:"
    ls -l "$EXTRACT_DIR" | sed 's/^/  /'
fi

echo "== run-sim =="
echo "host:        $(uname -n) $(uname -m) $(uname -r)"
echo "java:        $JAVA"
"$JAVA" -version 2>&1 | sed 's/^/  /'
echo "depot:       ${DEPOT:-<not found>}"
echo "mode:        ${SIM_MODE:-standalone}"
echo "classpath:   $CP"
echo "state dir:   $STATE_DIR"
echo "run dir:     $RUN_DIR"
echo "timeout:     ${TIMEOUT}s"
echo "args:        ${SIM_ARGS[*]}"

# Optional: supervise the sim with nativizer (measurement, fallback tests).
RUNNER=()
if [[ -n "${SIM_NATIVIZER:-}" ]]; then
    NAV_BIN="$SIM_NATIVIZER"
    # shellcheck disable=SC2088
    case "$NAV_BIN" in
        "~/"*) NAV_BIN="$HOME/${NAV_BIN#\~/}" ;;
    esac
    read -r -a nav_args <<< "${SIM_NATIVIZER_ARGS:-}"
    RUNNER=("$NAV_BIN" "${nav_args[@]}")
    echo "nativizer:   ${RUNNER[*]}"
fi

# shellcheck disable=SC2086
timeout --signal=TERM --kill-after=5 "$TIMEOUT" \
    "${RUNNER[@]}" "$JAVA" ${SIM_JAVA_OPTS:-} -cp "$CP" nativizer.sim.NecesseSim "${SIM_ARGS[@]}" \
    2>&1 | tee "$RUN_DIR/console.log"
RC=${PIPESTATUS[0]}
echo "$RC" > "$RUN_DIR/exit-code"

for f in latest.log result.json; do
    [[ -f "$STATE_DIR/$f" ]] && cp -f "$STATE_DIR/$f" "$RUN_DIR/$f"
done

if [[ "$RC" == "124" ]]; then
    echo "run-sim: killed after ${TIMEOUT}s (likely the steam-init hang)"
fi
echo "SIM_RUN_EXIT=$RC"
exit "$RC"
