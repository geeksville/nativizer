#!/usr/bin/env bash
# odin.sh -- deploy and test nativizer builds on an ARM64 test target (Odin 3)
# over SSH, or locally in the current devcontainer.
#
# The point is a fast, repeatable loop:
#
#   tools/odin/odin.sh build
#   tools/odin/odin.sh check
#   tools/odin/odin.sh deploy-run -- --steam --seconds 5
#   tools/odin/odin.sh logs
#
# Everything is collected under artifacts/odin/<timestamp>-<command>/ so a
# failure can be diagnosed later without asking the device again.
#
# Configuration (environment variables):
#   ODIN_HOST       SSH host/alias of the target          (default: odin)
#   ODIN_USER       remote user; empty = use ~/.ssh/config (default: empty)
#   ODIN_SSH_OPTS   extra ssh options (default: batch mode, 10 s connect)
#   ODIN_WORKDIR    remote work dir                      (default: ~/nativizer)
#   ODIN_TIMEOUT    seconds before the sim is killed     (default: 120)
#   ODIN_ARTIFACTS  local artifact root                  (default: <repo>/artifacts/odin)
#   ODIN_LOCAL=1    skip ssh; run the "remote" side in this container
#   SIM_DIST        installDist dir to deploy
#   SIM_JAVA        java binary on the target            (default: `java` on PATH)
#   SIM_RUNTIME     system|depot (depot = bundled JRE, for the FEX baseline)
#   SIM_DEPOT       path to the Necesse install on the target
#   SIM_MODE        standalone|depot (depot adds the game's lib/*.jar to -cp)
#   SIM_PREEXTRACT  directory of .so files to pre-populate the LWJGL dir
#   SIM_KEEP_LD_PRELOAD=1  do not strip LD_PRELOAD (diagnostics only)
#   SIM_EXTRA_CP    extra classpath entries (colon separated)
#   LAUNCHER_BIN    aarch64 nativizer binary to push for launcher-run
#                   (default: swapper/target/aarch64-unknown-linux-gnu/release/nativizer)
#
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SELF="$REPO_ROOT/tools/odin/odin.sh"
REMOTE_DIR="$REPO_ROOT/tools/odin/remote"

ODIN_HOST="${ODIN_HOST:-odin}"
ODIN_USER="${ODIN_USER:-}"
ODIN_DEST="${ODIN_USER:+$ODIN_USER@}${ODIN_HOST}"
ODIN_SSH_OPTS="${ODIN_SSH_OPTS:--o BatchMode=yes -o ConnectTimeout=10 -T}"
ODIN_TIMEOUT="${ODIN_TIMEOUT:-120}"
ODIN_LOCAL="${ODIN_LOCAL:-0}"
ODIN_ARTIFACTS="${ODIN_ARTIFACTS:-$REPO_ROOT/artifacts/odin}"
SIM_DIST="${SIM_DIST:-$REPO_ROOT/probes/necesse-sim/build/install/necesse-sim}"
LAUNCHER_BIN="${LAUNCHER_BIN:-$REPO_ROOT/swapper/target/aarch64-unknown-linux-gnu/release/nativizer}"

if [[ "$ODIN_LOCAL" == "1" ]]; then
    ODIN_WORKDIR="${ODIN_WORKDIR:-$HOME/.cache/nativizer/odin-local}"
else
    ODIN_WORKDIR="${ODIN_WORKDIR:-~/nativizer}"
fi

die() { printf 'odin.sh: %s\n' "$*" >&2; exit 1; }
info() { printf '== %s\n' "$*"; }
is_local() { [[ "$ODIN_LOCAL" == "1" ]]; }
mode_label() { if is_local; then echo "local (this container)"; else echo "ssh ($ODIN_DEST)"; fi; }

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
        ssh $ODIN_SSH_OPTS "$ODIN_DEST" "$cmd"
    fi
}

# Runs a tools/odin/remote script on the target, streaming its output.
# Arguments are quoted so they survive ssh's remote-shell parsing.
remote_script() {
    local script="$1"
    shift
    [[ -f "$script" ]] || die "missing script: $script"
    if is_local; then
        bash "$script" "$@"
    else
        local quoted="" arg
        for arg in "$@"; do
            quoted+=" $(printf '%q' "$arg")"
        done
        # shellcheck disable=SC2086
        ssh $ODIN_SSH_OPTS "$ODIN_DEST" "bash -s --$quoted" < "$script"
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
        rsync -a --delete -e "ssh $ODIN_SSH_OPTS" "$src"/ "$ODIN_DEST:$dst"/
    fi
}

sync_from_target() {
    local src="$1" dst="$2"
    mkdir -p "$dst"
    if is_local; then
        [[ -d "$(expand_home "$src")" ]] || return 0
        rsync -a "$(expand_home "$src")"/ "$dst"/
    else
        rsync -a -e "ssh $ODIN_SSH_OPTS" "$ODIN_DEST:$src"/ "$dst"/ 2>/dev/null || true
    fi
}

new_artifact_dir() {
    local stamp dir n=0
    stamp="$(date -u +%Y%m%dT%H%M%S)"
    dir="$ODIN_ARTIFACTS/$stamp-$1"
    while [[ -e "$dir" ]]; do
        n=$((n + 1))
        dir="$ODIN_ARTIFACTS/$stamp-$1-$n"
    done
    mkdir -p "$dir"
    printf '%s\n' "$dir"
}

last_run_dir() { printf '%s/necesse-sim/last-run\n' "$ODIN_WORKDIR"; }
# Quoted ~ is intentional: overwritten by the remote shell in ssh mode and by
# expand_home() in local mode.
# shellcheck disable=SC2088
state_dir_target() { printf '%s\n' '~/.local/state/nativizer/necesse-sim'; }

cmd_build() {
    [[ -d "$REPO_ROOT/probes/necesse-sim" ]] || die "probes/necesse-sim is missing"
    command -v java >/dev/null 2>&1 || \
        die "java not found -- run this inside the devcontainer (see .devcontainer/)"
    info "building necesse-sim (current container)"
    (cd "$REPO_ROOT/probes/necesse-sim" && ./gradlew --console=plain installDist)
}

cmd_check() {
    local dir
    dir="$(new_artifact_dir check)"
    info "checking target: $(mode_label)"
    set +e
    remote_script "$REMOTE_DIR/facts.sh" | tee "$dir/facts.txt"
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

cmd_facts() { cmd_check; }

cmd_deploy() {
    [[ -d "$SIM_DIST" ]] || die "missing $SIM_DIST -- run: $SELF build"
    local wd="$ODIN_WORKDIR"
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
    wd="$ODIN_WORKDIR"
    dist="$wd/necesse-sim"

    info "running necesse-sim on $(mode_label) (timeout ${ODIN_TIMEOUT}s)"
    info "args: ${args[*]}"
    set +e
    remote_script "$REMOTE_DIR/run-sim.sh" "$dist" "$ODIN_TIMEOUT" "${args[@]}" \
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
    info "collected into $dir"
}

cmd_launcher_run() {
    # Run the cross-built ARM64 nativizer on the target with the given arguments
    # (default: `version`). Local mode runs the repo binary through qemu; ssh
    # mode copies it to $ODIN_WORKDIR/nativizer first.
    local args=("$@")
    [[ ${#args[@]} -gt 0 ]] || args=(version)
    [[ -f "$LAUNCHER_BIN" ]] || \
        die "missing $LAUNCHER_BIN -- run: just build-launcher-arm (or cargo build --release --target aarch64-unknown-linux-gnu)"

    local dir bin
    dir="$(new_artifact_dir launcher)"
    if is_local; then
        bin="$LAUNCHER_BIN"
    else
        target_mkdir "$ODIN_WORKDIR/nativizer"
        info "deploying $(basename "$LAUNCHER_BIN") -> $ODIN_WORKDIR/nativizer ($(mode_label))"
        # shellcheck disable=SC2086
        rsync -a -e "ssh $ODIN_SSH_OPTS" "$LAUNCHER_BIN" "$ODIN_DEST:$ODIN_WORKDIR/nativizer/"
        bin="$ODIN_WORKDIR/nativizer/$(basename "$LAUNCHER_BIN")"
    fi

    info "running nativizer ${args[*]} on $(mode_label) (timeout ${ODIN_TIMEOUT}s)"
    set +e
    remote_script "$REMOTE_DIR/run-launcher.sh" "$bin" "$ODIN_TIMEOUT" "${args[@]}" \
        2>&1 | tee "$dir/console.log"
    local rc=${PIPESTATUS[0]}
    set -e
    printf '%s\n' "$rc" > "$dir/exit-code"
    info "exit code: $rc"
    local measure_dir="$HOME/.local/state/nativizer/measure"
    if is_local && [[ -f "$measure_dir/last-report.json" ]]; then
        mkdir -p "$dir/measure"
        cp -a "$measure_dir"/last.csv "$measure_dir"/last-report.txt "$measure_dir"/last-report.json "$dir/measure/" 2>/dev/null || true
        info "measurement: $dir/measure/last-report.json"
    elif ! is_local; then
        mkdir -p "$dir/measure"
        local file
        for file in last.csv last-report.json last-report.txt; do
            # shellcheck disable=SC2086
            ssh $ODIN_SSH_OPTS "$ODIN_DEST" "cat ~/.local/state/nativizer/measure/$file" \
                > "$dir/measure/$file" 2>/dev/null || rm -f "$dir/measure/$file"
        done
        [[ -s "$dir/measure/last-report.json" ]] && info "measurement: $dir/measure/last-report.json"
    fi
    info "artifacts: $dir"
    return "$rc"
}

cmd_shell() {
    if is_local; then
        exec "${SHELL:-bash}" -l
    fi
    # shellcheck disable=SC2086
    exec ssh $ODIN_SSH_OPTS "$ODIN_DEST"
}

cmd_logs() {
    local dir
    dir="$(ls -1d "$ODIN_ARTIFACTS"/*/ 2>/dev/null | sort | tail -n1 || true)"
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
odin.sh -- run necesse-sim on the ARM64 test target

usage: $0 <command> [options] [-- sim-args...]

commands:
  build          ./gradlew installDist in this container
  check          connectivity + environment facts from the target
  facts          alias for check
  deploy         rsync the installDist to the target work dir
  run [-- ...]   run the sim on the target, collect logs/artifacts
  deploy-run     build + deploy + run (the usual loop)
  launcher-run [-- args...]
                 run the aarch64 nativizer on the target (default: version)
  collect        pull the last run and the sim state dir from the target
  simlog [N]     last N lines of the sim log on the target (default 80)
  shell          interactive shell on the target
  logs           show the newest collected run/facts
  help           this text

defaults for run: --steam --seconds 5

examples:
  ODIN_LOCAL=1 $0 check                      # validate the harness in this container
  ODIN_LOCAL=1 $0 deploy-run -- --headless --no-steam
  ODIN_LOCAL=1 $0 launcher-run -- env        # aarch64 launcher under qemu
  $0 check                                   # real device (ssh odin)
  $0 launcher-run                            # `nativizer version` on the device
  $0 deploy-run -- --steam --seconds 10 --fullscreen --require-gamepad
  ODIN_TIMEOUT=30 $0 run -- --steam-init-fail   # verify the hang is detected

configuration: ODIN_HOST, ODIN_USER, ODIN_WORKDIR, ODIN_TIMEOUT, ODIN_ARTIFACTS,
ODIN_LOCAL, SIM_DIST, SIM_JAVA, SIM_RUNTIME, SIM_DEPOT, SIM_MODE,
SIM_PREEXTRACT, SIM_EXTRA_CP, LAUNCHER_BIN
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
        check | facts) cmd_check ;;
        deploy) cmd_deploy ;;
        run) cmd_run "$@" ;;
        deploy-run) cmd_deploy_run "$@" ;;
        launcher-run) cmd_launcher_run "$@" ;;
        collect) cmd_collect ;;
        simlog) cmd_simlog "$@" ;;
        shell) cmd_shell ;;
        logs) cmd_logs ;;
        help | -h | --help) usage ;;
        *) printf 'odin.sh: unknown command: %s\n\n' "$command" >&2; usage >&2; exit 2 ;;
    esac
}

main "$@"


