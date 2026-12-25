#!/usr/bin/env bash
# nativizer-target.sh -- the nativizer-specific device flows (necesse-sim, the
# aarch64 launcher, a real Steam depot) on top of armada-tools' generic SSH
# harness (tools/device/target/target.sh in the armada-tools repo).
#
# The generic harness lives in armada-tools: this repo no longer ships its own
# target.sh. Set ARMADA_TOOLS_DIR, or keep armada-tools next to this repo (or in
# ./armada-tools while the projects are still nested).
#
# usage: tools/remote/nativizer-target.sh <command> [options] [-- args...]
#   build | check [appid] | provision-java [ver] | deploy | run [-- sim args]
#   deploy-run | launcher-run [-- launcher args] | game-run [--appid ID]
#            [--nativizer "FLAGS"] [-- game args] | simlog [N] | collect
#   shell | logs
#
# Everything is collected under artifacts/nativizer-target/<UTC>-<command>/ and
# the generic harness output under artifacts/target/.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REMOTE_DIR="$HERE"
REPO_ROOT="$(cd "$HERE/../.." && pwd)"

die() { printf 'nativizer-target: %s\n' "$*" >&2; exit 1; }
info() { printf '== %s\n' "$*"; }

find_target_sh() {
    local candidate
    for candidate in "${ARMADA_TOOLS_DIR:-}" "$REPO_ROOT/armada-tools" "$REPO_ROOT/../armada-tools"; do
        [[ -n "$candidate" && -x "$candidate/tools/device/target/target.sh" ]] || continue
        printf '%s/tools/device/target/target.sh\n' "$candidate"
        return 0
    done
    return 1
}

TARGET_SH="$(find_target_sh)" || die "armada-tools target.sh not found; set ARMADA_TOOLS_DIR (e.g. ../armada-tools)"

SIM_DIST="${SIM_DIST:-$REPO_ROOT/probes/necesse-sim/build/install/necesse-sim}"
LAUNCHER_BIN="${LAUNCHER_BIN:-$REPO_ROOT/swapper/target/aarch64-unknown-linux-gnu/release/nativizer}"
GAME_NATIVIZER_ARGS="${GAME_NATIVIZER_ARGS:---measure --observe}"
TIMEOUT="${TARGET_TIMEOUT:-${ODIN_TIMEOUT:-120}}"

if [[ "${TARGET_LOCAL:-${ODIN_LOCAL:-0}}" == "1" ]]; then
    WD="${TARGET_WORKDIR:-${ODIN_WORKDIR:-$HOME/.cache/nativizer/target-local}}"
else
    WD="${TARGET_WORKDIR:-${ODIN_WORKDIR:-~/nativizer}}"
fi

artifact_dir() {
    local stamp dir n=0
    stamp="$(date -u +%Y%m%dT%H%M%S)"
    dir="$REPO_ROOT/artifacts/nativizer-target/$stamp-$1"
    while [[ -e "$dir" ]]; do n=$((n + 1)); dir="$REPO_ROOT/artifacts/nativizer-target/$stamp-$1-$n"; done
    mkdir -p "$dir"
    printf '%s\n' "$dir"
}

pull_extras() {
    local dir="$1"
    "$TARGET_SH" pull "$WD/necesse-sim/last-run" "$dir/last-run" >/dev/null 2>&1 || true
    # shellcheck disable=SC2088  # literal ~ expanded by the remote shell / expand_home
    "$TARGET_SH" pull '~/.local/state/nativizer/measure' "$dir/measure" >/dev/null 2>&1 || true
    info "artifacts: $dir"
}

cmd_build() {
    [[ -d "$REPO_ROOT/probes/necesse-sim" ]] || die "probes/necesse-sim is missing"
    command -v java >/dev/null 2>&1 || die "java not found -- run inside the nativizer devcontainer"
    info "building necesse-sim (current container)"
    (cd "$REPO_ROOT/probes/necesse-sim" && ./gradlew --console=plain installDist)
}

cmd_check() { "$TARGET_SH" check "$@"; }

cmd_provision_java() {
    JAVA_RUNTIME_ROOT="${JAVA_RUNTIME_ROOT:-~/.local/share/nativizer/runtimes}" \
        "$TARGET_SH" provision-java "$@"
}

cmd_deploy() {
    [[ -d "$SIM_DIST" ]] || die "missing $SIM_DIST -- run: $0 build"
    "$TARGET_SH" push "$SIM_DIST" "$WD/necesse-sim"
}

cmd_run() {
    local -a args=("$@")
    ((${#args[@]})) || args=(--steam --seconds 5)
    local dir rc
    dir="$(artifact_dir run)"
    set +e
    "$TARGET_SH" script "$REMOTE_DIR/run-sim.sh" "$WD/necesse-sim" "$TIMEOUT" "${args[@]}"
    rc=$?
    set -e
    pull_extras "$dir"
    return "$rc"
}

cmd_deploy_run() { cmd_build; cmd_deploy; cmd_run "$@"; }

cmd_launcher_run() {
    local -a args=("$@")
    ((${#args[@]})) || args=(version)
    [[ -f "$LAUNCHER_BIN" ]] || die "missing $LAUNCHER_BIN -- run: just build-launcher-arm"
    "$TARGET_SH" push "$LAUNCHER_BIN" "$WD/nativizer"
    "$TARGET_SH" script "$REMOTE_DIR/run-launcher.sh" "$WD/nativizer/$(basename "$LAUNCHER_BIN")" "$TIMEOUT" "${args[@]}"
}

cmd_game_run() {
    local appid="1169040" nav="$GAME_NATIVIZER_ARGS"
    local -a game_args=()
    while (($#)); do
        case "$1" in
            --appid) shift; appid="${1:?--appid needs a value}" ;;
            --nativizer) shift; nav="${1:?--nativizer needs a value}" ;;
            --) shift; game_args=("$@"); break ;;
            *) game_args+=("$1") ;;
        esac
        shift
    done
    local dir rc
    dir="$(artifact_dir game-run)"
    [[ -f "$LAUNCHER_BIN" ]] || die "missing $LAUNCHER_BIN -- run: just build-launcher-arm"
    "$TARGET_SH" push "$LAUNCHER_BIN" "$WD/nativizer"
    set +e
    "$TARGET_SH" script "$REMOTE_DIR/run-game.sh" "$WD/nativizer/$(basename "$LAUNCHER_BIN")" "$appid" "$TIMEOUT" "$nav" -- "${game_args[@]}"
    rc=$?
    set -e
    pull_extras "$dir"
    return "$rc"
}

cmd_simlog() {
    local lines="${1:-80}"
    "$TARGET_SH" exec -- bash -c "tail -n $lines ~/.local/state/nativizer/necesse-sim/latest.log"
}

cmd_collect() {
    local dir
    dir="$(artifact_dir collect)"
    "$TARGET_SH" pull "$WD/necesse-sim/last-run" "$dir/last-run" >/dev/null 2>&1 || true
    # shellcheck disable=SC2088  # literal ~ expanded by the remote shell / expand_home
    "$TARGET_SH" pull '~/.local/state/nativizer/necesse-sim' "$dir/state" >/dev/null 2>&1 || true
    # shellcheck disable=SC2088  # literal ~ expanded by the remote shell / expand_home
    "$TARGET_SH" pull '~/.local/state/nativizer/measure' "$dir/measure" >/dev/null 2>&1 || true
    info "collected into $dir"
}

cmd_shell() { "$TARGET_SH" shell; }
cmd_logs() { "$TARGET_SH" logs; }

usage() {
    sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'
}

main() {
    local command="${1:-help}"
    shift || true
    if [[ "${1:-}" == "--" ]]; then shift; fi
    case "$command" in
        build) cmd_build ;;
        check | facts) cmd_check "$@" ;;
        provision-java) cmd_provision_java "$@" ;;
        deploy) cmd_deploy ;;
        run) cmd_run "$@" ;;
        deploy-run) cmd_deploy_run "$@" ;;
        launcher-run) cmd_launcher_run "$@" ;;
        game-run) cmd_game_run "$@" ;;
        simlog) cmd_simlog "$@" ;;
        collect) cmd_collect ;;
        shell) cmd_shell ;;
        logs) cmd_logs ;;
        help | -h | --help) usage ;;
        *) printf 'nativizer-target: unknown command: %s\n\n' "$command" >&2; usage >&2; exit 2 ;;
    esac
}

main "$@"
