#!/usr/bin/env bash
# run-launcher.sh -- run the cross-built aarch64 nativizer on the target.
#
# Invoked by odin.sh (streamed over ssh, or run directly in the devcontainer
# for ODIN_LOCAL=1). On the ARM64 device the binary runs natively; on the
# x86_64 devcontainer it runs through qemu-aarch64-static, so the CLI paths can
# be smoke-tested without the device. Nothing is installed and nothing is
# written outside the launcher's own XDG state dir.
#
# usage: run-launcher.sh <binary> <timeout-seconds> [nativizer args...]
#
# Environment:
#   QEMU_AARCH64     qemu binary for cross-arch hosts (default: qemu-aarch64-static)
#   QEMU_SYSROOT     qemu -L sysroot (default: /usr/aarch64-linux-gnu)
set -uo pipefail

BIN="${1:?usage: run-launcher.sh <binary> <timeout> [args...]}"
shift
# target.sh passes paths like ~/nativizer/... literally over ssh.
# shellcheck disable=SC2088
case "$BIN" in
    "~/"*) BIN="$HOME/${BIN#\~/}" ;;
esac
TIMEOUT="${1:?usage: run-launcher.sh <binary> <timeout> [args...]}"
shift || true
LAUNCHER_ARGS=("$@")

[[ -x "$BIN" ]] || {
    echo "run-launcher: $BIN is not executable -- build/deploy first" >&2
    exit 2
}

case "$(uname -m)" in
    aarch64 | arm64) RUNNER=() ;;
    *)
        QEMU="${QEMU_AARCH64:-qemu-aarch64-static}"
        command -v "$QEMU" >/dev/null 2>&1 || {
            echo "run-launcher: $QEMU not found (cross-arch host)" >&2
            exit 2
        }
        RUNNER=("$QEMU" -L "${QEMU_SYSROOT:-/usr/aarch64-linux-gnu}")
        ;;
esac

echo "== run-launcher =="
echo "host:    $(uname -n) $(uname -m) $(uname -r)"
echo "binary:  $BIN"
echo "runner:  ${RUNNER[*]:-native}"
echo "timeout: ${TIMEOUT}s"
echo "args:    ${LAUNCHER_ARGS[*]}"

timeout --signal=TERM --kill-after=5 "$TIMEOUT" \
    "${RUNNER[@]}" "$BIN" "${LAUNCHER_ARGS[@]}" 2>&1
RC=$?

if [[ "$RC" == "124" ]]; then
    echo "run-launcher: killed after ${TIMEOUT}s"
fi
echo "LAUNCHER_RUN_EXIT=$RC"
exit "$RC"
