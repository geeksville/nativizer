#!/usr/bin/env bash
# target.sh -- deploy and test nativizer builds on any remote target over SSH,
# or locally in the current devcontainer.
#
# It is not tied to one device: the Steam Frame (`ssh steamos@frame`), the
# Odin 3, or `TARGET_LOCAL=1` for the devcontainer itself. The point is a fast,
# repeatable loop:
#
#   tools/target/target.sh check
#   tools/target/target.sh provision-java
#   tools/target/target.sh deploy-run -- --headless --no-steam --no-audio
#   tools/target/target.sh launcher-run -- fingerprint --appid 1169040
#   tools/target/target.sh game-run --appid 1169040
#
# Everything is collected under artifacts/target/<timestamp>-<command>/ so a
# failure can be diagnosed later without asking the device again.
#
# Configuration (environment variables):
#   TARGET_HOST      SSH host/alias of the target     (default: frame)
#   TARGET_USER      remote user; empty = ssh config (default: empty)
#   TARGET_SSH_OPTS  extra ssh options (default: batch mode, 10 s connect)
#   TARGET_WORKDIR   remote work dir                  (default: ~/nativizer)
#   TARGET_TIMEOUT   seconds before a run is killed   (default: 120)
#   TARGET_ARTIFACTS local artifact root              (default: <repo>/artifacts/target)
#   TARGET_LOCAL=1   skip ssh; run the "remote" side in this container
#   ODIN_HOST/USER/SSH_OPTS/WORKDIR/TIMEOUT/ARTIFACTS/LOCAL
#                    legacy aliases, still honoured (they are the old name)
#   SIM_DIST         installDist dir to deploy
#   SIM_JAVA         java binary on the target        (default: provisioned runtime, then `java`)
#   SIM_RUNTIME      system|depot (depot = bundled JRE, the FEX baseline)
#   SIM_DEPOT        path to the Necesse install on the target
#   SIM_MODE         standalone|depot (depot adds the game's lib/*.jar to -cp)
#   SIM_PREEXTRACT   directory of .so files to pre-populate the LWJGL dir
#   SIM_EXTRA_CP     extra classpath entries (colon separated)
#   SIM_STEAM=1      pass SteamAppId/SteamGameId/SteamClientLaunch to the sim
#   SIM_DISPLAY      DISPLAY to export (e.g. :1 on the Steam Frame)
#   SIM_XDG_RUNTIME_DIR  XDG_RUNTIME_DIR to export (gamescope, audio, Steam)
#   LAUNCHER_BIN     aarch64 nativizer binary
#                    (default: swapper/target/aarch64-unknown-linux-gnu/release/nativizer)
#   GAME_NATIVIZER_ARGS  nativizer flags for game-run (default: --measure --observe)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SELF="$REPO_ROOT/tools/target/target.sh"
REMOTE_DIR="$REPO_ROOT/tools/target/remote"

TARGET_HOST="${TARGET_HOST:-${ODIN_HOST:-frame}}"
TARGET_USER="${TARGET_USER:-${ODIN_USER:-}}"
TARGET_DEST="${TARGET_USER:+$TARGET_USER@}${TARGET_HOST}"
# ControlMaster matters on wifi handhelds: the first connection can take ~15 s,
# every later ssh/rsync reuses the master socket (milliseconds).
TARGET_SSH_OPTS="${TARGET_SSH_OPTS:-${ODIN_SSH_OPTS:--o BatchMode=yes -o ConnectTimeout=10 -o ControlMaster=auto -o ControlPath=~/.ssh/control-%r@%h:%p -o ControlPersist=120 -T}}"
TARGET_TIMEOUT="${TARGET_TIMEOUT:-${ODIN_TIMEOUT:-120}}"
TARGET_LOCAL="${TARGET_LOCAL:-${ODIN_LOCAL:-0}}"
TARGET_ARTIFACTS="${TARGET_ARTIFACTS:-${ODIN_ARTIFACTS:-$REPO_ROOT/artifacts/target}}"
SIM_DIST="${SIM_DIST:-$REPO_ROOT/probes/necesse-sim/build/install/necesse-sim}"
LAUNCHER_BIN="${LAUNCHER_BIN:-$REPO_ROOT/swapper/target/aarch64-unknown-linux-gnu/release/nativizer}"
GAME_NATIVIZER_ARGS="${GAME_NATIVIZER_ARGS:---measure --observe}"

if [[ "$TARGET_LOCAL" == "1" ]]; then
    TARGET_WORKDIR="${TARGET_WORKDIR:-${ODIN_WORKDIR:-$HOME/.cache/nativizer/target-local}}"
else
    TARGET_WORKDIR="${TARGET_WORKDIR:-${ODIN_WORKDIR:-~/nativizer}}"
fi

die() { printf 'target.sh: %s\n' "$*" >&2; exit 1; }
info() { printf '== %s\n' "$*"; }
is_local() { [[ "$TARGET_LOCAL" == "1" ]]; }
mode_label() { if is_local; then echo "local (this container)"; else echo "ssh ($TARGET_DEST)"; fi; }

expand_home() {
    # ~ is deliberately quoted: the local shell must not expand it; this helper
    # expands it for local mode, and the remote shell expands it for ssh mode.
    # shellcheck disable=SC2088
    case "$1" in
        "~/"*) printf '%s/%s' "$HOME" "${1#\~/}" ;;
        *) printf '%s' "$1" ;;
    esac
}

# Runs a shell command string on the target.
remote_sh() {
    local cmd="$1"
    if is_local; then
        bash -c "$cmd"
    else
        # shellcheck disable=SC2086
        ssh $TARGET_SSH_OPTS "$TARGET_DEST" "$cmd"
    fi
}

# Environment variables forwarded to the remote script (empty/unset = skipped).
FORWARDED_ENV=(
    SIM_JAVA SIM_RUNTIME SIM_DEPOT SIM_MODE SIM_PREEXTRACT SIM_LWJGL_VERSION
    SIM_KEEP_LD_PRELOAD SIM_STATE_DIR SIM_JAVA_OPTS SIM_EXTRA_CP SIM_STEAM
    SIM_DISPLAY SIM_XDG_RUNTIME_DIR SIM_NATIVIZER SIM_NATIVIZER_ARGS
    NATIVIZER_JAVA NATIVIZER_FORCE_SWAP NATIVIZER_NO_FALLBACK
    NATIVIZER_STEAMWORKS_LIB NATIVIZER_LWJGL_LIBS NATIVIZER_LIBGDX_LIBS
    NATIVIZER_STEAM_STUB NATIVIZER_STEAM_STUB_DIR
    GAME_JAVA_ARGS GAME_COMMAND GAME_DISPLAY GAME_XDG_RUNTIME_DIR
    GAME_ALLOW_INSTALL STEAM_ROOT
)

# Runs a tools/target/remote script on the target, streaming its output.
# Arguments are quoted so they survive ssh's remote-shell parsing; the SIM_*/
# GAME_* variables above are forwarded explicitly (ssh does not send the local
# environment).
remote_script() {
    local script="$1"
    shift
    [[ -f "$script" ]] || die "missing script: $script"
    local envs=() name
    for name in "${FORWARDED_ENV[@]}"; do
        if [[ -n "${!name:-}" ]]; then
            envs+=("$name=${!name}")
        fi
    done
    if is_local; then
        if ((${#envs[@]})); then
            env "${envs[@]}" bash "$script" "$@"
        else
            bash "$script" "$@"
        fi
    else
        local quoted="" arg
        for arg in "$@"; do
            quoted+=" $(printf '%q' "$arg")"
        done
        local prefix=""
        for arg in "${envs[@]}"; do
            prefix+="$(printf '%q' "$arg") "
        done
        # shellcheck disable=SC2086
        ssh $TARGET_SSH_OPTS "$TARGET_DEST" "${prefix}bash -s --$quoted" < "$script"
    fi
}

target_mkdir() {
    if is_local; then
        mkdir -p "$(expand_home "$1")"
    else
        remote_sh "mkdir -p $1"
    fi
}

sync_to_target() {
    local src="$1" dst="$2"
    if is_local; then
        mkdir -p "$(expand_home "$dst")"
        rsync -a --delete "$src"/ "$(expand_home "$dst")"/
    else
        rsync -a --delete -e "ssh $TARGET_SSH_OPTS" "$src"/ "$TARGET_DEST:$dst"/
    fi
}

sync_from_target() {
    local src="$1" dst="$2"
    mkdir -p "$dst"
    if is_local; then
        [[ -d "$(expand_home "$src")" ]] || return 0
        rsync -a "$(expand_home "$src")"/ "$dst"/
    else
        rsync -a -e "ssh $TARGET_SSH_OPTS" "$TARGET_DEST:$src"/ "$dst"/ 2>/dev/null || true
    fi
}

new_artifact_dir() {
    local stamp dir n=0
    stamp="$(date -u +%Y%m%dT%H%M%S)"
    dir="$TARGET_ARTIFACTS/$stamp-$1"
    while [[ -e "$dir" ]]; do
        n=$((n + 1))
        dir="$TARGET_ARTIFACTS/$stamp-$1-$n"
    done
    mkdir -p "$dir"
    printf '%s\n' "$dir"
}

last_run_dir() { printf '%s/necesse-sim/last-run\n' "$TARGET_WORKDIR"; }
# Quoted ~ is intentional: overwritten by the remote shell in ssh mode and by
# expand_home() in local mode.
# shellcheck disable=SC2088
state_dir_target() { printf '%s\n' '~/.local/state/nativizer/necesse-sim'; }

collect_measure() {
    local dir="$1"
    mkdir -p "$dir/measure"
    if is_local; then
        local src="$HOME/.local/state/nativizer/measure"
        if [[ -d "$src" ]]; then
            cp -a "$src"/last.csv "$src"/last-report.txt "$src"/last-report.json \
                "$dir/measure/" 2>/dev/null || true
        fi
    else
        local file
        for file in last.csv last-report.json last-report.txt; do
            # shellcheck disable=SC2086
            ssh $TARGET_SSH_OPTS "$TARGET_DEST" "cat ~/.local/state/nativizer/measure/$file" \
                > "$dir/measure/$file" 2>/dev/null || rm -f "$dir/measure/$file"
        done
    fi
    [[ -s "$dir/measure/last-report.json" ]] && info "measurement: $dir/measure/last-report.json"
    return 0
}

cmd_build() {
    [[ -d "$REPO_ROOT/probes/necesse-sim" ]] || die "probes/necesse-sim is missing"
    command -v java >/dev/null 2>&1 || \
        die "java not found -- run this inside the devcontainer (see .devcontainer/)"
    info "building necesse-sim (current container)"
    (cd "$REPO_ROOT/probes/necesse-sim" && ./gradlew --console=plain installDist)
}

cmd_check() {
    local appid="${APPID:-1169040}" dir
    if [[ "${1:-}" =~ ^[0-9]+$ ]]; then
        appid="$1"
    fi
    dir="$(new_artifact_dir check)"
    info "checking target: $(mode_label) (appid $appid)"
    set +e
    remote_script "$REMOTE_DIR/facts.sh" "$appid" | tee "$dir/facts.txt"
    local rc=${PIPESTATUS[0]}
    set -e
    printf '%s\n' "$rc" > "$dir/exit-code"
    info "facts: $dir/facts.txt"
    if grep -q '^FACTS_DONE' "$dir/facts.txt"; then
        info "target reachable"
    else
        die "target did not finish reporting facts (rc=$rc)"
    fi
    return "$rc"
}

cmd_facts() { cmd_check "$@"; }

cmd_provision_java() {
    local version="${1:-17.0.21.1+2}" dir
    dir="$(new_artifact_dir provision-java)"
    info "provisioning ARM64 JRE $version on $(mode_label)"
    set +e
    remote_script "$REMOTE_DIR/provision-java.sh" "$version" 2>&1 | tee "$dir/console.log"
    local rc=${PIPESTATUS[0]}
    set -e
    printf '%s\n' "$rc" > "$dir/exit-code"
    info "artifacts: $dir"
    return "$rc"
}

cmd_deploy() {
    [[ -d "$SIM_DIST" ]] || die "missing $SIM_DIST -- run: $SELF build"
    local wd="$TARGET_WORKDIR"
    info "deploying $SIM_DIST -> $wd/necesse-sim ($(mode_label))"
    target_mkdir "$wd"
    sync_to_target "$SIM_DIST" "$wd/necesse-sim"
    info "deployed $(du -sh "$SIM_DIST" | cut -f1)"
}

cmd_run() {
    local args=("$@")
    if [[ ${#args[@]} -eq 0 ]]; then
        args=(--steam --seconds 5)
    fi
    local dir wd dist
    dir="$(new_artifact_dir run)"
    wd="$TARGET_WORKDIR"
    dist="$wd/necesse-sim"

    info "running necesse-sim on $(mode_label) (timeout ${TARGET_TIMEOUT}s)"
    info "args: ${args[*]}"
    set +e
    remote_script "$REMOTE_DIR/run-sim.sh" "$dist" "$TARGET_TIMEOUT" "${args[@]}" \
        2>&1 | tee "$dir/console.log"
    local rc=${PIPESTATUS[0]}
    set -e
    printf '%s\n' "$rc" > "$dir/exit-code"

    sync_from_target "$(last_run_dir)" "$dir/last-run"
    if [[ -f "$dir/last-run/result.json" ]]; then
        cp "$dir/last-run/result.json" "$dir/result.json"
        if command -v jq >/dev/null 2>&1; then
            info "overall: $(jq -r '.overall // "?"' "$dir/result.json")"
        fi
    fi
    info "exit code: $rc"
    collect_measure "$dir"
    info "artifacts: $dir"
    return "$rc"
}

cmd_deploy_run() {
    cmd_build
    cmd_deploy
    cmd_run "$@"
}

cmd_collect() {
    local dir
    dir="$(new_artifact_dir collect)"
    info "collecting logs from $(mode_label)"
    sync_from_target "$(last_run_dir)" "$dir/last-run"
    sync_from_target "$(state_dir_target)" "$dir/state"
    collect_measure "$dir"
    info "collected into $dir"
}

LAUNCHER_REMOTE=""
deploy_launcher() {
    [[ -f "$LAUNCHER_BIN" ]] || \
        die "missing $LAUNCHER_BIN -- run: just build-launcher-arm (or cargo build --release --target aarch64-unknown-linux-gnu)"
    if is_local; then
        LAUNCHER_REMOTE="$LAUNCHER_BIN"
        return 0
    fi
    target_mkdir "$TARGET_WORKDIR/nativizer"
    info "deploying $(basename "$LAUNCHER_BIN") -> $TARGET_WORKDIR/nativizer ($(mode_label))"
    # shellcheck disable=SC2086
    rsync -a -e "ssh $TARGET_SSH_OPTS" "$LAUNCHER_BIN" "$TARGET_DEST:$TARGET_WORKDIR/nativizer/"
    LAUNCHER_REMOTE="$TARGET_WORKDIR/nativizer/$(basename "$LAUNCHER_BIN")"
}

cmd_launcher_run() {
    # Run the cross-built nativizer on the target with the given arguments
    # (default: `version`). Local mode runs the repo binary through qemu; ssh
    # mode copies it to $TARGET_WORKDIR/nativizer first.
    local args=("$@")
    [[ ${#args[@]} -gt 0 ]] || args=(version)
    local dir bin
    dir="$(new_artifact_dir launcher)"
    deploy_launcher; bin="$LAUNCHER_REMOTE"

    info "running nativizer ${args[*]} on $(mode_label) (timeout ${TARGET_TIMEOUT}s)"
    set +e
    remote_script "$REMOTE_DIR/run-launcher.sh" "$bin" "$TARGET_TIMEOUT" "${args[@]}" \
        2>&1 | tee "$dir/console.log"
    local rc=${PIPESTATUS[0]}
    set -e
    printf '%s\n' "$rc" > "$dir/exit-code"
    info "exit code: $rc"
    collect_measure "$dir"
    info "artifacts: $dir"
    return "$rc"
}

cmd_game_run() {
    # Launch a real installed depot through nativizer on the target:
    #
    #   target.sh game-run --appid 1169040
    #   GAME_NATIVIZER_ARGS="--measure --observe --json" target.sh game-run
    #   target.sh game-run --appid 1169040 -- --disablemods
    #
    # The remote script discovers the depot and its launch command, sets the
    # Steam environment, runs `nativizer <args> <depot command>` from the game
    # directory under a timeout, and leaves the report in the state dir.
    local appid="1169040" nav="$GAME_NATIVIZER_ARGS" game_args=()
    while (($#)); do
        case "$1" in
            --appid) shift; appid="${1:?--appid needs a value}" ;;
            --nativizer) shift; nav="${1:?--nativizer needs a value}" ;;
            --) shift; game_args=("$@"); break ;;
            *) game_args+=("$1") ;;
        esac
        shift
    done
    local dir bin
    dir="$(new_artifact_dir game-run)"
    deploy_launcher; bin="$LAUNCHER_REMOTE"

    info "running appid $appid through nativizer on $(mode_label) (timeout ${TARGET_TIMEOUT}s)"
    info "nativizer args: $nav"
    set +e
    remote_script "$REMOTE_DIR/run-game.sh" "$bin" "$appid" "$TARGET_TIMEOUT" "$nav" -- "${game_args[@]}" \
        2>&1 | tee "$dir/console.log"
    local rc=${PIPESTATUS[0]}
    set -e
    printf '%s\n' "$rc" > "$dir/exit-code"
    info "exit code: $rc"
    collect_measure "$dir"
    info "artifacts: $dir"
    return "$rc"
}

cmd_shell() {
    if is_local; then
        exec "${SHELL:-bash}" -l
    fi
    # shellcheck disable=SC2086
    exec ssh $TARGET_SSH_OPTS "$TARGET_DEST"
}

cmd_logs() {
    local dir
    dir="$(ls -1d "$TARGET_ARTIFACTS"/*/ 2>/dev/null | sort | tail -n1 || true)"
    [[ -n "$dir" ]] || die "no artifacts yet"
    info "latest artifacts: $dir"
    if [[ -f "$dir/last-run/console.log" ]]; then
        tail -n 80 "$dir/last-run/console.log"
    elif [[ -f "$dir/console.log" ]]; then
        tail -n 80 "$dir/console.log"
    elif [[ -f "$dir/facts.txt" ]]; then
        cat "$dir/facts.txt"
    else
        ls -la "$dir"
    fi
}

cmd_simlog() {
    local lines="${1:-80}"
    info "last $lines lines of the sim log on $(mode_label)"
    if is_local; then
        tail -n "$lines" "$HOME/.local/state/nativizer/necesse-sim/latest.log"
    else
        remote_sh "tail -n $lines ~/.local/state/nativizer/necesse-sim/latest.log"
    fi
}



usage() {
    cat <<EOF
target.sh -- run nativizer builds on any remote target (default: $TARGET_HOST)

usage: $0 <command> [options] [-- sim-args...]

commands:
  build            ./gradlew installDist in this container
  check [APPID]    connectivity + environment facts from the target
  facts            alias for check
  provision-java [VERSION]
                   install a pinned ARM64 Temurin JRE on the target
  deploy           rsync the installDist to the target work dir
  run [-- ...]     run the sim on the target, collect logs/artifacts
  deploy-run       build + deploy + run (the usual sim loop)
  launcher-run [-- args...]
                   push the aarch64 nativizer and run it (default: version)
  game-run [--appid ID] [--nativizer "FLAGS"] [-- game args...]
                   run an installed depot through nativizer (default appid 1169040)
  collect          pull the last run, the sim state and the measurement report
  simlog [N]       last N lines of the sim log on the target (default 80)
  shell            interactive shell on the target
  logs             show the newest collected run/facts
  help             this text

defaults for run: --steam --seconds 5
defaults for game-run: TARGET_TIMEOUT=120, nativizer flags: $GAME_NATIVIZER_ARGS

examples:
  TARGET_LOCAL=1 $0 check                    # validate the harness here
  $0 check                                   # Steam Frame over ssh
  $0 provision-java                          # ARM64 Temurin 17 JRE
  $0 launcher-run -- fingerprint --appid 1169040
  $0 deploy-run -- --headless --no-steam --no-audio
  SIM_DISPLAY=:1 SIM_XDG_RUNTIME_DIR=/run/user/1000 \\
    $0 deploy-run -- --no-steam --no-audio --seconds 20
  $0 game-run --appid 1169040
  TARGET_TIMEOUT=30 $0 run -- --steam-init-fail   # verify the hang is detected

configuration: TARGET_HOST, TARGET_USER, TARGET_SSH_OPTS, TARGET_WORKDIR,
TARGET_TIMEOUT, TARGET_ARTIFACTS, TARGET_LOCAL (legacy ODIN_* aliases work),
SIM_DIST, SIM_JAVA, SIM_RUNTIME, SIM_DEPOT, SIM_MODE, SIM_PREEXTRACT,
SIM_EXTRA_CP, SIM_STEAM, SIM_DISPLAY, SIM_XDG_RUNTIME_DIR, LAUNCHER_BIN,
GAME_NATIVIZER_ARGS
EOF
}

main() {
    local command="${1:-help}"
    shift || true
    # Allow "--" as a separator before sim args.
    if [[ "${1:-}" == "--" ]]; then
        shift
    fi
    case "$command" in
        build) cmd_build ;;
        check | facts) cmd_check "$@" ;;
        provision-java) cmd_provision_java "$@" ;;
        deploy) cmd_deploy ;;
        run) cmd_run "$@" ;;
        deploy-run) cmd_deploy_run "$@" ;;
        launcher-run) cmd_launcher_run "$@" ;;
        game-run) cmd_game_run "$@" ;;
        collect) cmd_collect ;;
        simlog) cmd_simlog "$@" ;;
        shell) cmd_shell ;;
        logs) cmd_logs ;;
        help | -h | --help) usage ;;
        *) printf 'target.sh: unknown command: %s\n\n' "$command" >&2; usage >&2; exit 2 ;;
    esac
}

main "$@"

