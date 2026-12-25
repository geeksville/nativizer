#!/usr/bin/env bash
# run-necesse.sh -- launch the *unmodified* Necesse depot in the devcontainer.
#
# This is the ground truth for nativizer: before trusting `necesse-sim`, the
# ARM64 swap or the watchdog, prove that the real Steam depot -- its own
# Temurin 17 JRE, LWJGL 3.4.1 and steamworks4j-1.10.2-FAIR natives -- starts and
# reaches Steamworks on Intel. The launch line and environment mirror the
# contract captured in doc/plans/target-spec-necesse.md (§1.2, §1.3); later the
# same script is the reference for the ARM64 runtime swap.
#
# Steam itself is installed on demand by `bin/install-steam.sh`. This script
# installs the *game* on demand through the running Steam client
# (`steam steam://install/1169040`) and waits for the depot to appear. It is
# read-only against the install: no file inside steamapps/ is ever written.
#
# Privacy: the game's own log and the console logs kept by this script contain
# the logged-in SteamID/login name. They live under ~/.local/state/nativizer/
# (never in the repo); do not paste them into docs -- see
# .clinerules/privacy-rules.md.
#
# Usage: run-necesse.sh [options] [-- <extra game arguments>]
#   --status          report Steam/depot/display facts and exit
#   --install-only    install/update the depot, do not launch
#   --no-install      fail instead of installing a missing depot
#   --via-steam       launch through `steam -applaunch` (Steam's own config;
#                     ignores extra game args, incompatible with --datadir)
#   --dry-run         print the resolved environment and command, then exit
#   --timeout SECS    stop the game after SECS (0 = wait for it to exit)
#   --datadir DIR     game `-datadir` (save/config root; must follow the jar)
#   --nativizer BIN   launch through the nativizer wrapper (`nativizer %command%`)
#   --measure         force measurement on  (default: on for nativizer runs)
#   --no-measure      disable measurement (old pass-through behaviour)
#   --ignore-start S  steady-state warm-up excluded from the summary (default 10)
#   -h, --help        show this help
#
# Environment overrides:
#   APPID=1169040                  app to install/launch
#   STEAM_ROOT=...                 Steam root (auto-detected: native, Flatpak)
#   NECESSE_INSTALL_TIMEOUT=1800   seconds to wait for the depot download
#   NECESSE_RUN_STATE_DIR=...      where console logs are kept
#                                  (default ~/.local/state/nativizer/necesse-run)
#   NATIVIZER_BIN=...              default for --nativizer
#
# Exit status: 0 = the game started and stayed up (quit or stopped by
# --timeout), 1 = install/launch failure, 2 = bad usage.
set -euo pipefail

APPID="${APPID:-1169040}"
INSTALL_TIMEOUT="${NECESSE_INSTALL_TIMEOUT:-1800}"
STATE_DIR="${NECESSE_RUN_STATE_DIR:-$HOME/.local/state/nativizer/necesse-run}"

ALLOW_INSTALL=1
INSTALL_ONLY=0
STATUS_ONLY=0
VIA_STEAM=0
DRY_RUN=0
TIMEOUT=0
DATADIR=""
NATIVIZER="${NATIVIZER_BIN:-}"
GAME_ARGS=()

say() { printf '== %s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
usage_die() { printf 'error: %s (try --help)\n' "$*" >&2; exit 2; }

while (($#)); do
  case "$1" in
    --status) STATUS_ONLY=1 ;;
    --install-only) INSTALL_ONLY=1 ;;
    --no-install) ALLOW_INSTALL=0 ;;
    --via-steam) VIA_STEAM=1 ;;
    --dry-run) DRY_RUN=1 ;;
    --timeout)
      shift
      [[ "${1:-}" =~ ^[0-9]+$ ]] || usage_die "--timeout needs a number of seconds"
      TIMEOUT="$1"
      ;;
    --datadir)
      shift
      [[ -n "${1:-}" ]] || usage_die "--datadir needs a path"
      DATADIR="$1"
      ;;
    --nativizer)
      shift
      [[ -n "${1:-}" ]] || usage_die "--nativizer needs a path to the launcher"
      NATIVIZER="$1"
      ;;
    --measure) export NATIVIZER_MEASURE=1 ;;
    --no-measure) export NATIVIZER_MEASURE=0 ;;
    --ignore-start)
      shift
      [[ "${1:-}" =~ ^[0-9]+([.][0-9]+)?$ ]] || usage_die "--ignore-start needs seconds"
      export NATIVIZER_IGNORE_START="$1"
      ;;
    -h|--help) awk 'NR==1{next} /^#/{sub(/^# ?/,""); print; next} {exit}' "$0"; exit 0 ;;
    --) shift; GAME_ARGS=("$@"); break ;;
    *) usage_die "unknown argument: $1" ;;
  esac
  shift
done

# The game runs with cwd = install dir, so a relative launcher path would break.
if [[ -n "$NATIVIZER" ]]; then
  NATIVIZER="$(readlink -f "$NATIVIZER" || true)"
  [[ -n "$NATIVIZER" ]] || die "cannot resolve the nativizer path"
fi

# --- Steam discovery (same precedence as armada-tools tools/probes/inspect-steam-game.sh) ----------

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

refresh_app() { # sets LIB ACF INSTALLDIR BUILDID STATE GAME; fails if absent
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
  GAME="$LIB/steamapps/common/${INSTALLDIR:-Necesse}"
}

is_installed() {
  [[ -n "${STATE:-}" ]] || return 1
  (( (STATE & 4) != 0 && (STATE & 2) == 0 )) || return 1
  [[ -x "$GAME/jre/bin/java" && -f "$GAME/Necesse.jar" ]]
}

depot_log() { # the game's own log for the AppData path in use
  if [[ -n "$DATADIR" ]]; then
    printf '%s/latest-log.txt' "$DATADIR"
  else
    printf '%s/.config/Necesse/latest-log.txt' "$HOME"
  fi
}

print_status() {
  say "Steam"
  printf 'root:        %s\n' "$STEAM"
  printf 'running:     %s\n' "$(steam_running && echo yes || echo no)"
  printf 'client:      %s\n' "$(command -v steam || echo '<missing>')"
  printf 'libraries:\n'
  printf '  %s\n' "${LIBS[@]}"

  say "Depot (appid $APPID)"
  if refresh_app; then
    printf 'appmanifest: %s\n' "$ACF"
    printf 'install dir: %s\n' "$GAME"
    printf 'buildid:     %s\n' "${BUILDID:-?}"
    printf 'StateFlags:  %s\n' "${STATE:-?}"
    if is_installed; then
      printf 'installed:   yes\n'
      printf 'depot java:  %s\n' "$("$GAME/jre/bin/java" -version 2>&1 | head -n1)"
    else
      printf 'installed:   no (download incomplete or update pending)\n'
    fi
  else
    printf 'appmanifest: absent (not installed in any library)\n'
  fi
  printf 'game log:    %s\n' "$(depot_log)"

  say "Session"
  printf 'DISPLAY=%s WAYLAND_DISPLAY=%s\n' "${DISPLAY:-<unset>}" "${WAYLAND_DISPLAY:-<unset>}"
  if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
    warn "no display: the game needs an X11/Wayland session to open its window"
  fi
  printf 'host:        %s (%s)\n' "$(uname -m)" "$(uname -s)"
  if refresh_app && is_installed; then
    echo "NECESSE_STATUS installed=yes buildid=${BUILDID:-?}"
  else
    echo "NECESSE_STATUS installed=no"
  fi
}

# --- Install ---------------------------------------------------------------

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

  say "asking Steam to install appid $APPID (needs a logged-in client)"
  steam "steam://install/$APPID" >/dev/null 2>&1 || true

  local waited=0 next_report=0 pct=0 downloaded=0 total=0
  while (( waited < INSTALL_TIMEOUT )); do
    if refresh_app && is_installed; then
      say "installed: $GAME (buildid ${BUILDID:-?})"
      return 0
    fi
    if refresh_app; then
      downloaded="$(acf_field BytesDownloaded "$ACF" || true)"
      total="$(acf_field BytesToDownload "$ACF" || true)"
      if [[ "$total" =~ ^[0-9]+$ ]] && (( total > 0 )) && [[ "$downloaded" =~ ^[0-9]+$ ]]; then
        pct=$(( downloaded * 100 / total ))
      fi
    fi
    if (( waited >= next_report )); then
      printf '   ... %3ss  StateFlags=%s  downloaded=%s%% (%s/%s bytes)\n' \
        "$waited" "${STATE:-?}" "$pct" "${downloaded:-0}" "${total:-0}"
      next_report=$(( waited + 30 ))
    fi
    sleep 5
    waited=$(( waited + 5 ))
  done
  die "depot did not finish installing within ${INSTALL_TIMEOUT}s
       is the Steam client logged in and does the account own appid $APPID?
       raise NECESSE_INSTALL_TIMEOUT=... for a slow connection"
}

# --- Launch ----------------------------------------------------------------

# The depot's own JVM tuning (target-spec §1.2, mirrored by StartServer.sh).
JVM_FLAGS=(
  -XX:+UnlockExperimentalVMOptions
  -XX:+UseG1GC
  -XX:+ExplicitGCInvokesConcurrent
  -XX:G1NewSizePercent=20
  -XX:G1ReservePercent=20
  -XX:MaxGCPauseMillis=50
  -XX:G1HeapRegionSize=32M
  -Xms512m
  -Xmx4G
)

build_launch() { # -> LAUNCH_ENV[] LAUNCH_RUNNER[] LAUNCH_CMD[]
  LAUNCH_ENV=(
    "SteamAppId=$APPID"
    "SteamGameId=$APPID"
    "SteamClientLaunch=1"
    "SteamOverlayGameId=$APPID"
  )
  # Steam points Mesa's shader cache at the library's shadercache/<appid>; the
  # container home is otherwise not writable in the place Mesa falls back to.
  if [[ -n "${LIB:-}" && -d "$LIB/steamapps/shadercache/$APPID" ]]; then
    LAUNCH_ENV+=("MESA_SHADER_CACHE_DIR=$LIB/steamapps/shadercache/$APPID")
  fi
  if (( VIA_STEAM )); then
    if [[ -n "$NATIVIZER" ]]; then
      usage_die "--nativizer cannot be combined with --via-steam"
    fi
    if [[ -n "$DATADIR" ]]; then
      usage_die "--datadir cannot be used with --via-steam (Steam's own launch config)"
    fi
    if [[ ${#GAME_ARGS[@]} -gt 0 ]]; then
      warn "--via-steam uses Steam's own launch config; extra game args are ignored"
    fi
    LAUNCH_RUNNER=()
    LAUNCH_CMD=(steam -applaunch "$APPID")
    return
  fi
  LAUNCH_CMD=("$GAME/jre/bin/java" "${JVM_FLAGS[@]}" -jar Necesse.jar)
  if [[ -n "$DATADIR" ]]; then
    LAUNCH_CMD+=(-datadir "$DATADIR")
  fi
  if [[ ${#GAME_ARGS[@]} -gt 0 ]]; then
    LAUNCH_CMD+=("${GAME_ARGS[@]}")
  fi
  # Wrapper mode: nativizer receives exactly the command Steam would have run.
  if [[ -n "$NATIVIZER" ]]; then
    [[ -x "$NATIVIZER" ]] || die "nativizer binary is not executable: $NATIVIZER"
    LAUNCH_CMD=("$NATIVIZER" "${LAUNCH_CMD[@]}")
  fi
  LAUNCH_RUNNER=()
  if (( TIMEOUT > 0 )); then
    LAUNCH_RUNNER=(timeout -s TERM --kill-after=10 "$TIMEOUT")
  fi
}

print_command() {
  printf 'cwd: %s\n' "$GAME"
  printf 'env:\n'
  printf '  %s\n' "${LAUNCH_ENV[@]}"
  printf 'command:\n  '
  printf '%q ' "${LAUNCH_RUNNER[@]}" "${LAUNCH_CMD[@]}"
  printf '\n'
}

launch_direct() { # $1 = console log; returns the game's exit status
  local log="$1" rc
  if [[ -n "$NATIVIZER" ]]; then
    say "launching through nativizer (cwd=$GAME)"
  else
    say "launching the depot JVM (cwd=$GAME)"
  fi
  ( cd "$GAME" && exec env "${LAUNCH_ENV[@]}" "${LAUNCH_RUNNER[@]}" "${LAUNCH_CMD[@]}" ) \
    2>&1 | tee -a "$log"
  rc="${PIPESTATUS[0]}"
  return "$rc"
}

find_game_pid() { # the depot JVM (works for direct and pressure-vessel launches)
  local p
  for p in $(pgrep -x java 2>/dev/null || true); do
    if tr '\0' ' ' <"/proc/$p/cmdline" 2>/dev/null | grep -q 'jre/bin/java .*Necesse\.jar'; then
      printf '%s\n' "$p"
      return 0
    fi
  done
  return 1
}

launch_via_steam() { # Steam detaches the game; track the depot JVM, honour --timeout
  local pid waited=0 i
  say "asking Steam to launch appid $APPID (Steam's own launch configuration)"
  steam -applaunch "$APPID" >/dev/null 2>&1 || true
  while (( waited < 120 )); do
    if pid="$(find_game_pid)"; then
      say "game process is up (pid $pid)"
      if (( TIMEOUT > 0 )); then
        say "leaving it running for ${TIMEOUT}s"
        sleep "$TIMEOUT"
        kill -TERM "$pid" 2>/dev/null || true
        for ((i = 0; i < 10; i++)); do
          kill -0 "$pid" 2>/dev/null || break
          sleep 1
        done
      fi
      return 0
    fi
    sleep 2
    waited=$(( waited + 2 ))
  done
  return 1
}

# --- Main ------------------------------------------------------------------

mkdir -p "$STATE_DIR"

if (( STATUS_ONLY )); then
  print_status
  exit 0
fi

if ! refresh_app; then
  LIB="$STEAM"
  GAME="$STEAM/steamapps/common/Necesse"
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

build_launch
if (( DRY_RUN )); then
  print_command
  exit 0
fi

LOG="$STATE_DIR/console-$(date +%Y%m%d-%H%M%S).log"
GAMELOG="$(depot_log)"
if [[ -n "$DATADIR" ]]; then
  mkdir -p "$DATADIR"
fi
steam_running || warn "Steam is not running; Steamworks init will fail (start 'steam' and log in)"

STARTED="$(date +%s)"
rc=0
if (( VIA_STEAM )); then
  launch_via_steam || { warn "Steam did not report the game running"; rc=1; }
else
  set +e
  launch_direct "$LOG"
  rc=$?
  set -e
fi
RAN_FOR=$(( $(date +%s) - STARTED ))

# --- Verdict ---------------------------------------------------------------
# Success = the depot reached Steamworks (the game logs an authenticated
# client start). How the process later ends -- clean quit, stopped by our
# --timeout, or Steam's pipe-teardown assert when the window is closed
# abruptly -- does not change that.

fresh_log() { # the current run only; latest-log.txt is rewritten per launch
  [[ -f "$GAMELOG" ]] || return 0
  local start
  start="$(grep -an 'Started logging to:' "$GAMELOG" | tail -n1 | cut -d: -f1)"
  if [[ -n "$start" ]]; then
    tail -n +"$start" "$GAMELOG"
  else
    cat "$GAMELOG"
  fi
}

RUNLOG="$(fresh_log)"
STEAM_STATE=fail
grep -qi 'Started client on version' <<<"$RUNLOG" && STEAM_STATE=ok

VERDICT=PASS
REASONS=()
NOTES=()
if [[ -z "$RUNLOG" ]]; then
  VERDICT=FAIL
  REASONS+=("no game log written at $GAMELOG")
elif grep -qi -e 'could not load platform' -e 'steamfailed' -e 'steam api init failed' <<<"$RUNLOG"; then
  VERDICT=FAIL
  REASONS+=("Steamworks init failed (see $GAMELOG)")
elif [[ "$STEAM_STATE" != ok ]]; then
  VERDICT=FAIL
  REASONS+=("game never reported an authenticated client start (see $GAMELOG)")
fi

case "$rc" in
  0|124|137|143) : ;;           # quit by the player, or stopped by --timeout/TERM
  *)
    if [[ "$VERDICT" != PASS ]]; then
      REASONS+=("game exited rc=$rc (see $LOG)")
    elif grep -qi 'pipes.cpp' <<<"$RUNLOG"; then
      NOTES+=("exit rc=$rc: Steam IPC teardown after the window closed -- not a startup failure")
    else
      NOTES+=("exit rc=$rc after reaching Steamworks")
    fi
    ;;
esac

say "game log ($GAMELOG)"
grep -E '^\[[^]]*\][[:space:]]*(OS arch|Java version|Java path|LWJGL version|Working dir|AppData path|Natives path):' <<<"$RUNLOG" |
  sed -E 's/^\[[^]]*\][[:space:]]*/  /' | tail -n 10 || true
grep -iE 'Started logging|Initializing SteamPlatform|SteamAPI_Init|Started client|Workshop|Could not load platform' <<<"$RUNLOG" |
  tail -n 5 | sed -E 's/^\[[^]]*\][[:space:]]*/  /' || true
say "console log: $LOG"

for n in "${NOTES[@]+"${NOTES[@]}"}"; do say "note: $n"; done
for r in "${REASONS[@]+"${REASONS[@]}"}"; do warn "$r"; done
MEASURE_DIR="$HOME/.local/state/nativizer/measure"
if [[ -n "$NATIVIZER" && -f "$MEASURE_DIR/last-report.txt" ]]; then
  say "measurement report: $MEASURE_DIR/last-report.txt"
  say "measurement csv:    $MEASURE_DIR/last.csv"
fi
printf 'NECESSE_RUN appid=%s buildid=%s steam=%s exit=%s ran=%ss verdict=%s\n' \
  "$APPID" "${BUILDID:-?}" "$STEAM_STATE" "$rc" "$RAN_FOR" "$VERDICT"
[[ "$VERDICT" == PASS ]] || exit 1

