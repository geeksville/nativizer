# nativizer -- everyday development tasks.
#
# Everything here runs inside the repo devcontainer (`.devcontainer/`), which
# ships the pinned toolchain and `just` itself; see
# `.clinerules/environment-rules.md`. Recipes run with the repo root as their
# working directory.
#
#   just                  list the recipes
#   just test             everything that needs no device and no Steam client
#   just run-n-intel      the real depot through nativizer, observation mode
#   just run-n-swapped    the real depot through nativizer, forced host-JVM swap
#   just run-n-arm        cross-build the ARM64 launcher and run it (qemu/device)

set shell := ["bash", "-euo", "pipefail", "-c"]

sim := "probes/necesse-sim"
sim_dist := sim + "/build/install/necesse-sim"
launcher := "swapper/target/release/nativizer"

[doc('List the available recipes')]
default:
    @just --list

# Build the Java reproducer into probes/necesse-sim/build/install/necesse-sim.
[doc('Build the Java reproducer (necesse-sim installDist)')]
build-sim:
    cd {{sim}} && ./gradlew --console=plain installDist

# Build the Intel (x86_64) launcher.
[doc('Build the Intel (x86_64) launcher')]
build-launcher:
    cd swapper && cargo build --release

# Cross-build the ARM64 launcher (run it with `run-n-arm`).
[doc('Cross-build the ARM64 launcher')]
build-launcher-arm:
    cd swapper && cargo build --release --target aarch64-unknown-linux-gnu

# shellcheck is limited to warnings because the existing scripts carry a few
# info-level notes.
[doc('PII guard, fmt/clippy/tests, sim build + headless run, shellcheck')]
test: build-sim
    tools/check-no-pii.sh
    cd swapper && cargo fmt --check
    cd swapper && cargo clippy --all-targets
    cd swapper && cargo test
    shellcheck --severity=warning tools/odin/odin.sh tools/odin/remote/*.sh bin/*.sh tools/check-no-pii.sh probes/inspect-necesse.sh
    java -cp '{{sim_dist}}/lib/*' nativizer.sim.NecesseSim --headless --no-steam --no-audio

# Launch the real depot through nativizer in observation mode (x86_64 default:
# fingerprint, print facts, then exec Steam's original command untouched).
# Needs a running, logged-in Steam client owning appid 1169040.
#
#   just run-n-intel               # 90 s soak
#   just run-n-intel 30            # shorter
#   just run-n-intel 120 -disablemods
[doc('Real depot through nativizer, observation mode (needs Steam)')]
run-n-intel timeout="30" *args: build-launcher
    set -- {{args}}; if [[ ${1:-} == "--" ]]; then shift; fi; if (($#)); then set -- -- "$@"; fi; bin/run-necesse.sh --timeout "{{timeout}}" --nativizer {{launcher}} "$@"

# Same depot, but with NATIVIZER_FORCE_SWAP=1: the depot JRE is replaced by a
# host JVM. Still x86_64, so this proves the swap mechanism, not the ARM64 win.
#
#   just run-n-swapped
#   just run-n-swapped 30 /usr/lib/jvm/temurin-17-jdk-amd64/bin/java
[doc('Real depot through nativizer, forced host-JVM swap (needs Steam)')]
run-n-swapped timeout="30" java="" *args: build-launcher
    set -- {{args}}; if [[ ${1:-} == "--" ]]; then shift; fi; if (($#)); then set -- -- "$@"; fi; if [[ -n "{{java}}" ]]; then export NATIVIZER_JAVA="{{java}}"; fi; NATIVIZER_FORCE_SWAP=1 bin/run-necesse.sh --timeout "{{timeout}}" --nativizer {{launcher}} "$@"

# Cross-build the ARM64 launcher and run it on the target. With ODIN_LOCAL=1 it
# runs under qemu-aarch64-static in this container instead of over ssh.
#
#   ODIN_LOCAL=1 just run-n-arm       # qemu smoke test here
#   just run-n-arm                    # ssh odin: `nativizer version`
#   just run-n-arm env                # on the device
[doc('Run the ARM64 launcher: qemu locally (ODIN_LOCAL=1) or ssh odin')]
run-n-arm *args: build-launcher-arm
    tools/odin/odin.sh launcher-run -- {{args}}
