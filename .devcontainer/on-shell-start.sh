#!/bin/bash
# Sourced by every interactive shell in the nativizer devcontainer
# (wired up by post-create.sh).

TITLE="nativizer-dev"

# Set the terminal tab title (Ptyxis and most terminals honour OSC 0/2).
if [[ -n "$PTYXIS_VERSION" ]]; then
    if [[ -n "$ZSH_VERSION" ]]; then
        export DISABLE_AUTO_TITLE="true"
        precmd() { printf '\033]0;%s\007' "$TITLE"; }
    else
        printf '\033]0;%s\007' "$TITLE"
    fi
fi

# Always land in the repo, even if the shell opens somewhere else.
if [[ -d /workspaces/nativizer ]]; then
    cd /workspaces/nativizer || true
fi

# Repo helper scripts (bin/install-steam.sh, ...) on PATH in every session.
case ":$PATH:" in
    *":/workspaces/nativizer/bin:"*) ;;
    *) export PATH="/workspaces/nativizer/bin:$PATH" ;;
esac

# The aarch64 sysroot for qemu smoke tests comes from gcc-aarch64-linux-gnu:
#   qemu-aarch64-static -L /usr/aarch64-linux-gnu \
#     swapper/target/aarch64-unknown-linux-gnu/release/nativizer version

echo "nativizer dev shell (JDK 17, Rust + aarch64 cross toolchain, qemu)"
echo "  test everything  : just test"
echo "  build reproducer : ./probes/necesse-sim/gradlew -p probes/necesse-sim installDist"
echo "  test launcher    : (cd swapper && cargo fmt --check && cargo clippy --all-targets && cargo test)"
echo "  device           : tools/odin/odin.sh check   (ODIN_LOCAL=1 runs it in this container)"
echo "  steam on demand  : install-steam.sh           (then: steam, log in once)"
