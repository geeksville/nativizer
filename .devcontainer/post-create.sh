#!/usr/bin/env bash
# Runs once after the devcontainer is created (devcontainer.json postCreateCommand).
set -euo pipefail

REPO=/workspaces/nativizer
cd "$REPO"

echo "== nativizer devcontainer: post-create"

# --- Shell integration ---------------------------------------------------------
for rc in "$HOME/.bashrc" "$HOME/.zshrc"; do
    [[ -f "$rc" ]] || touch "$rc"
    grep -qF "$REPO/.devcontainer/on-shell-start.sh" "$rc" ||
        printf 'source %s/.devcontainer/on-shell-start.sh\n' "$REPO" >> "$rc"
done

# VS Code shell integration (command history, cwd tracking, decorations).
# shellcheck disable=SC2016  # the quoted text is meant for the shell rc file
grep -qF 'code --locate-shell-integration-path bash' "$HOME/.bashrc" ||
    echo '[[ "$TERM_PROGRAM" == "vscode" ]] && . "$(code --locate-shell-integration-path bash)"' >> "$HOME/.bashrc"
# shellcheck disable=SC2016
grep -qF 'code --locate-shell-integration-path zsh' "$HOME/.zshrc" ||
    echo '[[ "$TERM_PROGRAM" == "vscode" ]] && . "$(code --locate-shell-integration-path zsh)"' >> "$HOME/.zshrc"

# --- Git config ----------------------------------------------------------------
# ~/.gitconfig is bind-mounted from the host (see devcontainer.json). Do not
# rewrite the host file: copy it into the container and let GIT_CONFIG_GLOBAL
# (set in devcontainer.json) point git at the copy, with the credential helper
# adjusted to the container's /usr/bin/gh.
if [[ -f "$HOME/.gitconfig" ]]; then
    cp "$HOME/.gitconfig" "$HOME/.gitconfig.container"
    if command -v gh >/dev/null 2>&1; then
        for host in github.com gist.github.com; do
            git config --file "$HOME/.gitconfig.container" \
                --unset-all "credential.https://$host.helper" || true
            git config --file "$HOME/.gitconfig.container" \
                --add "credential.https://$host.helper" '!/usr/bin/gh auth git-credential'
        done
    fi
fi

# --- Warm the pinned Gradle wrapper -------------------------------------------
# Gradle is not preinstalled; the wrapper fetches the version in
# gradle-wrapper.properties once into ~/.gradle. Doing it here keeps the first
# `installDist` fast. A network miss should not fail container creation, so only
# warn.
echo "-- warming the Gradle wrapper"
(cd "$REPO/probes/necesse-sim" && ./gradlew --version >/dev/null) \
    || echo "   warning: could not warm the Gradle wrapper (run ./gradlew manually later)"

# --- Toolchain report -----------------------------------------------------------
echo "-- toolchain"
java -version 2>&1 | head -n1
javac -version 2>&1 | head -n1
rustc --version
cargo --version
echo "   rust targets: $(rustup target list --installed | tr '\n' ' ')"
aarch64-linux-gnu-gcc --version | head -n1
qemu-aarch64-static --version | head -n1
echo "   gradle wrapper: probes/necesse-sim/gradlew (9.7.1)"

# The game's steamworks4j jar is not redistributable; remind the developer if
# the build cannot use the real one. The upstream 1.10.0 fallback in
# build.gradle does not implement the FAIR API the sim calls, so it fails at
# compile time rather than producing a misleading artifact.
if [[ ! -f "$REPO/probes/necesse-sim/libs/steamworks4j-1.10.2-FAIR.jar" ]]; then
    echo
    echo "note: probes/necesse-sim/libs/steamworks4j-1.10.2-FAIR.jar is missing."
    echo "      Copy it from the game install (see probes/necesse-sim/libs/README.md)"
    echo "      or bind-mount the Steam library and build with"
    echo "      -PnecesseDir=<Necesse install>."
fi

echo "== post-create done"
