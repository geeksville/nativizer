#!/usr/bin/env bash
# run-game.sh -- launch an installed Steam depot through nativizer on the target.
#
# Invoked by target.sh game-run (streamed over ssh, or run directly for
# TARGET_LOCAL=1). Read-only against the depot: nothing inside
# steamapps/common/<game> is written. The Steam environment Steam itself would
# set is exported so the game and Steamworks see a normal launch.
#
# usage: run-game.sh <nativizer> <appid> <timeout> <nativizer-args-string> [-- game args...]
#
# Environment:
#   GAME_JAVA_ARGS     extra JVM flags for the `java -jar` form
#   GAME_COMMAND       explicit launch command line (overrides discovery)
#   GAME_DISPLAY       DISPLAY to export (e.g. :1)
#   GAME_XDG_RUNTIME_DIR  XDG_RUNTIME_DIR to export
#   GAME_ALLOW_INSTALL 1 = ask Steam to install a missing depot (default 0)
set -uo pipefail

BIN="${1:?usage: run-game.sh <nativizer> <appid> <timeout> <nativizer-args> [-- game args...]}"
APPID="${2:?usage: run-game.sh <nativizer> <appid> <timeout> <nativizer-args> [-- game args...]}"
TIMEOUT="${3:?usage: run-game.sh <nativizer> <appid> <timeout> <nativizer-args> [-- game args...]}"
shift 3
# target.sh passes paths like ~/nativizer/... literally over ssh.
# shellcheck disable=SC2088
case "$BIN" in
    "~/"*) BIN="$HOME/${BIN#\~/}" ;;
esac
NAV_ARGS="${1:-}"
shift || true
[[ "${1:-}" == "--" ]] && shift
GAME_ARGS=("$@")

say() { printf '== %s\n' "$*"; }
die() { printf 'run-game: %s\n' "$*" >&2; exit 2; }

[[ -x "$BIN" ]] || die "$BIN is not executable -- deploy the launcher first"
[[ -n "${GAME_DISPLAY:-}" ]] && export DISPLAY="$GAME_DISPLAY"
[[ -n "${GAME_XDG_RUNTIME_DIR:-}" ]] && export XDG_RUNTIME_DIR="$GAME_XDG_RUNTIME_DIR"

# --- Steam discovery ---------------------------------------------------------

STEAM=""
for candidate in "${STEAM_ROOT:-}" "$HOME/.steam/steam" "$HOME/.local/share/Steam" \
    "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam"; do
    [[ -n "$candidate" ]] || continue
    [[ -f "$candidate/steamapps/libraryfolders.vdf" ]] || continue
    STEAM="$candidate"
    break
done
[[ -n "$STEAM" ]] || die "no Steam root found on this target"

vdf_paths() { sed -n 's/^[[:space:]]*"path"[[:space:]]*"\([^"]*\)".*/\1/p' "$1"; }
acf_field() { sed -n "s/^[[:space:]]*\"$1\"[[:space:]]*\"\\([^\"]*\\)\".*/\\1/p" "$2" | head -n1; }

ACF=""
LIB=""
while IFS= read -r lib; do
    if [[ -f "$lib/steamapps/appmanifest_${APPID}.acf" ]]; then
        LIB="$lib"
        ACF="$lib/steamapps/appmanifest_${APPID}.acf"
        break
    fi
done < <({ printf '%s\n' "$STEAM"; vdf_paths "$STEAM/steamapps/libraryfolders.vdf"; } |
    awk 'NF && !seen[$0]++')

[[ -n "$ACF" ]] || die "appid $APPID is not installed in any library"
INSTALLDIR="$(acf_field installdir "$ACF")"
BUILDID="$(acf_field buildid "$ACF")"
STATE="$(acf_field StateFlags "$ACF")"
GAME="$LIB/steamapps/common/${INSTALLDIR:-$APPID}"
if [[ ! -d "$GAME" ]]; then
    if [[ "${GAME_ALLOW_INSTALL:-0}" == "1" ]]; then
        say "asking Steam to install appid $APPID"
        steam "steam://install/$APPID" >/dev/null 2>&1 || true
        sleep 5
    fi
    [[ -d "$GAME" ]] || die "install dir missing: $GAME"
fi

# --- Launch command ----------------------------------------------------------

largest_jar() {
    local size path best="" best_size=0
    while IFS=' ' read -r size path; do
        [[ -n "$path" ]] || continue
        if ((size > best_size)); then
            best="$path"
            best_size="$size"
        fi
    done < <(find "$GAME" -maxdepth 1 -type f -name '*.jar' -printf '%s %p\n' 2>/dev/null || true)
    [[ -n "$best" ]] && printf '%s\n' "$best"
}

CMD=()
KIND=""
if [[ -n "${GAME_COMMAND:-}" ]]; then
    # shellcheck disable=SC2206
    CMD=($GAME_COMMAND)
    KIND="override"
elif [[ -f "$GAME/config.json" ]]; then
    for launcher in "$GAME"/songsofsyx "$GAME"/spacehaven; do
        if [[ -x "$launcher" ]]; then
            CMD=("./$(basename "$launcher")")
            KIND="packr-launcher"
            break
        fi
    done
    if [[ ${#CMD[@]} -eq 0 ]]; then
        launcher="$(find "$GAME" -maxdepth 1 -type f -perm -u+x \
            ! -name '*.jar' ! -name '*.so' ! -name '*.png' ! -name '*.json' -print -quit 2>/dev/null || true)"
        if [[ -n "$launcher" ]]; then
            CMD=("./$(basename "$launcher")")
            KIND="packr-launcher"
        fi
    fi
elif [[ -x "$GAME/LinuxNvidiaFix.sh" ]]; then
    CMD=(./LinuxNvidiaFix.sh)
    KIND="shell-wrapper"
fi
if [[ ${#CMD[@]} -eq 0 && -x "$GAME/jre/bin/java" ]]; then
    jar="$(largest_jar || true)"
    if [[ -n "$jar" ]]; then
        # shellcheck disable=SC2206
        CMD=(./jre/bin/java ${GAME_JAVA_ARGS:-} -jar "${jar#"$GAME"/}")
        KIND="java-jar"
    fi
fi
if [[ ${#CMD[@]} -eq 0 ]]; then
    for candidate in run.sh start.sh launch.sh; do
        if [[ -x "$GAME/$candidate" ]]; then
            CMD=("./$candidate")
            KIND="shell-wrapper"
            break
        fi
    done
fi
[[ ${#CMD[@]} -gt 0 ]] || die "no launch command discovered in $GAME (set GAME_COMMAND)"

LAUNCH_ENV=(
    "SteamAppId=$APPID"
    "SteamGameId=$APPID"
    "SteamClientLaunch=1"
    "SteamOverlayGameId=$APPID"
)

echo "== run-game =="
printf '%-12s %s\n' host "$(uname -n) $(uname -m) $(uname -r)"
printf '%-12s %s\n' appid "$APPID"
printf '%-12s %s\n' appmanifest "$ACF"
printf '%-12s %s\n' buildid "${BUILDID:-?}"
printf '%-12s %s (StateFlags %s)\n' game "$GAME" "$STATE"
printf '%-12s %s (%s)\n' launch "${CMD[*]}" "$KIND"
printf '%-12s %s\n' nativizer "$BIN $NAV_ARGS"
printf '%-12s %s\n' display "${DISPLAY:-<unset>}"
printf '%-12s %s\n' timeout "${TIMEOUT}s"
printf '%-12s %s\n' args "${GAME_ARGS[*]}"

RUN_DIR="$HOME/.local/state/nativizer/steam-game"
mkdir -p "$RUN_DIR"
LOG="$RUN_DIR/last-run.log"
: > "$LOG"

# nativizer is invoked exactly like Steam's `nativizer %command%` launch option:
# the arguments are the command Steam would have run.
# shellcheck disable=SC2086
set +e
(
    cd "$GAME" && exec env "${LAUNCH_ENV[@]}" \
        timeout --signal=TERM --kill-after=5 "$TIMEOUT" \
        "$BIN" $NAV_ARGS "${CMD[@]}" "${GAME_ARGS[@]}"
) 2>&1 | tee -a "$LOG"
RC=${PIPESTATUS[0]}
set -e

if [[ "$RC" == "124" ]]; then
    echo "run-game: killed after ${TIMEOUT}s (expected for a timeout-bounded run)"
fi
echo "GAME_RUN_EXIT=$RC"
exit "$RC"

