#!/usr/bin/env bash
# run-steam-game.sh -- install and launch any Java-based Steam game, optionally
# through the nativizer wrapper.
#
# Read-only against the depot: nothing inside steamapps/common/<game> is written.
# The launch command is discovered by inspection:
#   1. `--command "..."` override
#   2. a native Packr launcher (`config.json` + `songsofsyx`/`spacehaven`)
#   3. `LinuxNvidiaFix.sh` if the depot ships only that wrapper
#   4. `jre/bin/java -jar <largest root jar>` (pass --java-args for tuning)
#
# Usage: run-steam-game.sh --appid ID [options] [-- game args...]
#   --appid ID          Steam app id (or set APPID=)
#   --status            print Steam/depot/launch facts and exit
#   --install-only      install/update the depot, do not launch
#   --no-install        fail instead of installing a missing depot
#   --timeout SECS      stop the game after SECS (0 = wait for exit)
#   --nativizer BIN     wrap the launch command (`nativizer %command%`)
#   --command "..."     explicit launch command (shell words)
#   --java-args "..."   JVM flags for the generic `java -jar` path
#   --measure / --no-measure
#   --ignore-start SECS measurement warm-up
#   --dry-run           print the resolved command and exit
#   -h, --help          show this help
#
# Environment: APPID, STEAM_ROOT, STEAM_GAME_STATE_DIR, NATIVIZER_BIN,
# NATIVIZER_LIBGDX_LIBS (ARM64 LibGDX override dir).
#
# Exit status: 0 = ran (or status/install/dry-run), 1 = failure, 2 = usage.
set -euo pipefail

APPID="${APPID:-}"
TIMEOUT=0
ALLOW_INSTALL=1
INSTALL_ONLY=0
STATUS_ONLY=0
DRY_RUN=0
NATIVIZER="${NATIVIZER_BIN:-}"
COMMAND_OVERRIDE=""
JAVA_ARGS=()
GAME_ARGS=()
STATE_DIR="${STEAM_GAME_STATE_DIR:-$HOME/.local/state/nativizer/steam-game}"

say() { printf '== %s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
usage_die() { printf 'error: %s (try --help)\n' "$*" >&2; exit 2; }

while (($#)); do
  case "$1" in
    --appid) shift; APPID="${1:-}"; [[ -n "$APPID" ]] || usage_die "--appid needs a value" ;;
    --status) STATUS_ONLY=1 ;;
    --install-only) INSTALL_ONLY=1 ;;
    --no-install) ALLOW_INSTALL=0 ;;
    --timeout)
      shift
      [[ "${1:-}" =~ ^[0-9]+$ ]] || usage_die "--timeout needs seconds"
      TIMEOUT="$1"
      ;;
    --nativizer) shift; NATIVIZER="${1:-}"; [[ -n "$NATIVIZER" ]] || usage_die "--nativizer needs a path" ;;
    --command) shift; COMMAND_OVERRIDE="${1:-}"; [[ -n "$COMMAND_OVERRIDE" ]] || usage_die "--command needs a command line" ;;
    --java-args)
      shift
      [[ -n "${1:-}" ]] || usage_die "--java-args needs a value"
      # shellcheck disable=SC2206
      JAVA_ARGS=($1)
      ;;
    --measure) export NATIVIZER_MEASURE=1 ;;
    --no-measure) export NATIVIZER_MEASURE=0 ;;
    --ignore-start)
      shift
      [[ "${1:-}" =~ ^[0-9]+([.][0-9]+)?$ ]] || usage_die "--ignore-start needs seconds"
      export NATIVIZER_IGNORE_START="$1"
      ;;
    --dry-run) DRY_RUN=1 ;;
    -h|--help) awk 'NR==1{next} /^#/{sub(/^# ?/,""); print; next} {exit}' "$0"; exit 0 ;;
    --) shift; GAME_ARGS=("$@"); break ;;
    *) usage_die "unknown argument: $1" ;;
  esac
  shift
done

[[ -n "$APPID" ]] || usage_die "--appid is required (or set APPID)"
if [[ -n "$NATIVIZER" ]]; then
  NATIVIZER="$(readlink -f "$NATIVIZER" || true)"
  [[ -n "$NATIVIZER" ]] || die "cannot resolve the nativizer path"
fi

# --- Steam discovery ---------------------------------------------------------

find_steam_root() {
  local c
  for c in \
    "${STEAM_ROOT:-}" \
    "$HOME/.steam/steam" \
    "$HOME/.local/share/Steam" \
    "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam"; do
    [[ -n "$c" && -f "$c/steamapps/libraryfolders.vdf" ]] || continue
    readlink -f "$c"
    return 0
  done
  return 1
}

vdf_paths() { sed -n 's/^[[:space:]]*"path"[[:space:]]*"\([^"]*\)".*/\1/p' "$1"; }
acf_field() { sed -n "s/^[[:space:]]*\"$1\"[[:space:]]*\"\([^\"]*\)\".*/\1/p" "$2" | head -n1; }

STEAM="$(find_steam_root || true)"
[[ -n "$STEAM" ]] || die "no Steam root found; run bin/install-steam.sh and start Steam once"
mapfile -t LIBS < <({ printf '%s\n' "$STEAM"; vdf_paths "$STEAM/steamapps/libraryfolders.vdf"; } |
  awk 'NF && !seen[$0]++')

steam_running() {
  local pid
  pid="$(cat "$HOME/.steam/steam.pid" 2>/dev/null || true)"
  [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null
}

refresh_app() { # sets LIB ACF INSTALLDIR BUILDID STATE NAME GAME; fails if absent
  local lib
  LIB=""
  ACF=""
  for lib in "${LIBS[@]}"; do
    if [[ -f "$lib/steamapps/appmanifest_${APPID}.acf" ]]; then
      LIB="$lib"
      ACF="$lib/steamapps/appmanifest_${APPID}.acf"
      break
    fi
  done
  [[ -n "$ACF" ]] || return 1
  INSTALLDIR="$(acf_field installdir "$ACF")"
  BUILDID="$(acf_field buildid "$ACF")"
  STATE="$(acf_field StateFlags "$ACF")"
  NAME="$(acf_field name "$ACF")"
  GAME="$LIB/steamapps/common/${INSTALLDIR:-$APPID}"
}

is_installed() {
  [[ -n "${STATE:-}" ]] || return 1
  (( (STATE & 4) != 0 && (STATE & 2) == 0 )) || return 1
  [[ -d "$GAME" ]]
}

# Picks the largest root .jar; paths may contain spaces.
largest_jar() {
  local size path best="" best_size=0
  while IFS=' ' read -r size path; do
    [[ -n "$path" ]] || continue
    if (( size > best_size )); then
      best="$path"
      best_size="$size"
    fi
  done < <(find "$GAME" -maxdepth 1 -type f -name '*.jar' -printf '%s %p\n' 2>/dev/null || true)
  [[ -n "$best" ]] && printf '%s\n' "$best"
}

detect_launch() {
  LAUNCH_CMD=()
  LAUNCH_KIND=""
  if [[ -n "$COMMAND_OVERRIDE" ]]; then
    # shellcheck disable=SC2206
    LAUNCH_CMD=($COMMAND_OVERRIDE)
    LAUNCH_KIND="override"
    return
  fi
  if [[ -f "$GAME/config.json" ]]; then
    local launcher
    for launcher in "$GAME/songsofsyx" "$GAME/spacehaven"; do
      if [[ -x "$launcher" ]]; then
        LAUNCH_CMD=("./$(basename "$launcher")")
        LAUNCH_KIND="packr-launcher"
        return
      fi
    done
    launcher="$(find "$GAME" -maxdepth 1 -type f -perm -u+x \
      ! -name '*.jar' ! -name '*.so' ! -name '*.png' ! -name '*.json' -print -quit 2>/dev/null || true)"
    if [[ -n "$launcher" ]]; then
      LAUNCH_CMD=("./$(basename "$launcher")")
      LAUNCH_KIND="packr-launcher"
      return
    fi
  fi
  if [[ -x "$GAME/LinuxNvidiaFix.sh" ]]; then
    LAUNCH_CMD=(./LinuxNvidiaFix.sh)
    LAUNCH_KIND="shell-wrapper"
    return
  fi
  if [[ -x "$GAME/jre/bin/java" ]]; then
    local jar
    jar="$(largest_jar || true)"
    if [[ -n "$jar" ]]; then
      LAUNCH_CMD=(./jre/bin/java "${JAVA_ARGS[@]}" -jar "${jar#"$GAME"/}")
      LAUNCH_KIND="java-jar"
      return
    fi
  fi
  local candidate
  for candidate in run.sh start.sh launch.sh; do
    if [[ -x "$GAME/$candidate" ]]; then
      LAUNCH_CMD=("./$candidate")
      LAUNCH_KIND="shell-wrapper"
      return
    fi
  done
  die "no launch command discovered in $GAME (use --command)"
}

print_status() {
  say "Steam"
  printf 'root:        %s\n' "$STEAM"
  printf 'running:     %s\n' "$(steam_running && echo yes || echo no)"
  say "App (appid $APPID)"
  if refresh_app; then
    printf 'name:        %s\n' "${NAME:-?}"
    printf 'appmanifest: %s\n' "$ACF"
    printf 'install dir: %s\n' "$GAME"
    printf 'buildid:     %s\n' "${BUILDID:-?}"
    printf 'StateFlags:  %s\n' "${STATE:-?}"
    printf 'installed:   %s\n' "$(is_installed && echo yes || echo no)"
    if [[ -d "$GAME" ]]; then
      detect_launch
      printf 'launch:      %s (%s)\n' "${LAUNCH_CMD[*]}" "$LAUNCH_KIND"
      printf 'jre:         %s\n' "$([[ -x "$GAME/jre/bin/java" ]] && "$GAME/jre/bin/java" -version 2>&1 | head -n1 || echo '<none>')"
    fi
  else
    printf 'appmanifest: absent (not installed in any library)\n'
  fi
}

start_steam() {
  steam_running && return 0
  say "starting the Steam client in silent mode"
  mkdir -p "$STATE_DIR"
  nohup steam -silent >"$STATE_DIR/steam-start.log" 2>&1 &
  local i
  for ((i = 0; i < 60; i++)); do
    steam_running && return 0
    sleep 1
  done
  return 1
}

install_depot() {
  (( ALLOW_INSTALL )) || die "appid $APPID is not installed and --no-install was given"
  start_steam || die "Steam is not running and would not start; launch 'steam' once and log in"
  say "asking Steam to install appid $APPID"
  steam "steam://install/$APPID" >/dev/null 2>&1 || true
  local waited=0
  while (( waited < 1800 )); do
    if refresh_app && is_installed; then
      say "installed: $GAME (buildid ${BUILDID:-?})"
      return 0
    fi
    sleep 5
    waited=$((waited + 5))
    if (( waited % 30 == 0 )); then
      printf '   ... waiting for the depot (%ss)\n' "$waited"
    fi
  done
  die "depot did not install within 1800s; is Steam logged in and does the account own appid $APPID?"
}

# --- Main -------------------------------------------------------------------

mkdir -p "$STATE_DIR"

if ! refresh_app; then
  LIB="$STEAM"
  GAME="$STEAM/steamapps/common/$APPID"
fi

if (( STATUS_ONLY )); then
  print_status
  exit 0
fi

if ! is_installed; then
  if (( DRY_RUN )); then
    warn "appid $APPID is not installed; a real run would install it first"
  else
    install_depot
    refresh_app || die "appmanifest disappeared right after the install"
  fi
fi

if (( INSTALL_ONLY )); then
  say "install-only: done"
  exit 0
fi

detect_launch

LAUNCH_ENV=(
  "SteamAppId=$APPID"
  "SteamGameId=$APPID"
  "SteamClientLaunch=1"
  "SteamOverlayGameId=$APPID"
)
RUNNER=()
if (( TIMEOUT > 0 )); then
  RUNNER=(timeout -s TERM --kill-after=10 "$TIMEOUT")
fi
if [[ -n "$NATIVIZER" ]]; then
  LAUNCH_CMD=("$NATIVIZER" "${LAUNCH_CMD[@]}")
fi

if (( DRY_RUN )); then
  printf 'cwd: %s\n' "$GAME"
  printf 'launch: %s (%s)\n' "${LAUNCH_CMD[*]}" "$LAUNCH_KIND"
  printf 'env:\n  %s\n' "${LAUNCH_ENV[*]}"
  exit 0
fi

LOG="$STATE_DIR/console-$(date +%Y%m%d-%H%M%S).log"
STARTED="$(date +%s)"
steam_running || warn "Steam is not running; games that need Steamworks may fail"
say "launching appid $APPID via $LAUNCH_KIND (cwd=$GAME)"
set +e
( cd "$GAME" && exec env "${LAUNCH_ENV[@]}" "${RUNNER[@]}" "${LAUNCH_CMD[@]}" "${GAME_ARGS[@]}" ) \
  2>&1 | tee -a "$LOG"
RC="${PIPESTATUS[0]}"
set -e
RAN_FOR=$(( $(date +%s) - STARTED ))

VERDICT=PASS
case "$RC" in
  0|124|137|143) : ;;
  *) VERDICT=FAIL ;;
esac
if (( RAN_FOR == 0 )); then
  VERDICT=FAIL
fi
MEASURE_DIR="$HOME/.local/state/nativizer/measure"
if [[ -n "$NATIVIZER" && -f "$MEASURE_DIR/last-report.txt" ]]; then
  say "measurement report: $MEASURE_DIR/last-report.txt"
fi
printf 'STEAM_GAME appid=%s name=%s buildid=%s launcher=%s exit=%s ran=%ss verdict=%s\n' \
  "$APPID" "${NAME:-?}" "${BUILDID:-?}" "$LAUNCH_KIND" "$RC" "$RAN_FOR" "$VERDICT"
[[ "$VERDICT" == PASS ]] || exit 1

