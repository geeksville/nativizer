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
#   just target-check     probe any remote target (default: ssh steamos@frame)
#   just target-launcher  cross-build the ARM64 launcher and run it on the target
#   just target-game      run the real depot through nativizer on the target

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
    cd {{sim}} && ./gradlew --console=plain -q installDist

# Build the Intel (x86_64) launcher.
[doc('Build the Intel (x86_64) launcher')]
build-launcher:
    cd swapper && cargo build --release

# Cross-build the ARM64 launcher (run it with `run-n-arm`).
[doc('Cross-build the ARM64 launcher')]
build-launcher-arm:
    cd swapper && cargo build --release --target aarch64-unknown-linux-gnu

[doc('Install the bundled ARM64 LibGDX overrides into the user data dir')]
install-native-overrides:
    bin/install-native-overrides.sh

# Fake Steamworks JNI for nativizer --steam-stub (dev/demo only; see steam-stub/).
# Builds aarch64 + x86_64 into swapper/native-overrides/steam-stub/<arch>/.
[doc('Build the fake Steamworks JNI used by --steam-stub')]
build-steam-stub:
    steam-stub/build.sh

# Real ARM64 Steamworks pair: pinned upstream clone + Valve SDK 1.64 linuxarm64.
# Needs network on the first run (upstream tag, SDK mirror + jnigen jars).
[doc('Build the real ARM64 libsteamworks4j.so (FAIR 1.10.2; upstream tag + SDK)')]
build-steamworks4j:
    steamworks4j-build/build.sh

[doc('Build Space Haven’s upstream steamworks4j 1.10.0 ARM64 pair')]
build-steamworks-spacehaven:
    steamworks4j-build/build.sh --variant upstream-1.10.0

[doc('Build Eden’s steamworks4j 1.9.0 + 17 networking natives (ARM64)')]
build-steamworks-osaris:
    steamworks4j-build/build.sh --variant osaris-1.9.0

[doc('Fetch native/class payloads (LWJGL 3.3.3/3.4.1, LibGDX 1.12.1; arm64+x64)')]
fetch-payloads:
    bin/fetch-payloads.sh

# shellcheck is limited to warnings because the existing scripts carry a few
# info-level notes.
[doc('PII guard, fmt/clippy/tests, sim build + headless run, measurement smoke, shellcheck')]
test: build-sim build-launcher build-steam-stub
    tools/check-no-pii.sh
    cd swapper && cargo fmt --check
    cd swapper && cargo clippy --all-targets
    cd swapper && cargo test
    shellcheck --severity=warning tools/target/target.sh tools/target/remote/*.sh bin/*.sh steam-stub/build.sh steamworks4j-build/*.sh .clinerules/skills/*/scripts/*.sh tools/check-no-pii.sh probes/inspect-necesse.sh mac-experiment/tools/*.sh tools/odin3-backup/odin3-backup.sh tools/armada-btrfs.sh
    awk '/<<.MOUNTER_EOF./{f=1;next} /^MOUNTER_EOF$/{f=0} f' tools/armada-btrfs.sh > /tmp/sd-btrfs-mount.sh && shellcheck --severity=warning /tmp/sd-btrfs-mount.sh
    python3 -c 'import ast, pathlib, sys; [ast.parse(p.read_text()) for p in map(pathlib.Path, sys.argv[1:])]' .clinerules/skills/benchmarking/scripts/*.py mac-experiment/tools/*.py tools/perf_capture.py tools/perf_capture_remote.py tools/odin3-backup/odin3_backup.py
    java -cp '{{sim_dist}}/lib/*' nativizer.sim.NecesseSim --headless --no-steam --no-audio
    report="$(mktemp -d)"; trap 'rm -rf "$report"' EXIT; \
    swapper/target/release/nativizer --measure --json --ignore-start=0 --fps=off --report "$report" \
      run -- java -cp '{{sim_dist}}/lib/*' nativizer.sim.NecesseSim \
      --headless --no-steam --no-audio --seconds 2 \
      | jq -e '.schema == "nativizer.measure/1" and .metrics.game_rss_mb.count > 0 and .metrics.game_ram_pct.count > 0'

# --- Generic Steam game recipes ---------------------------------------------
# `just games` lists the verified profiles; other app ids are inspectable but
# need NATIVIZER_FORCE_SWAP=1 before they may swap on aarch64.

[doc('List known/verified game profiles')]
games:
    @echo "1169040  Necesse           (Java 17, LWJGL 3.4.1, Steamworks)"
    @echo "1279600  Songs of Syx Demo (Java 21, Packr, bundled LWJGL incl. arm64)"
    @echo "979110   Space Haven       (Java 17, Packr, LibGDX 1.12.1 incl. arm64)"
    @echo "2570210  Eden Crafters     (Windows depot, native JVM, LibGDX 1.12.1 + LWJGL 3.3.3)"
    @echo "other    generic Java     (fingerprint/measure; inspect-only on ARM)"

[doc('Install a Steam game depot (just install-game 1279600)')]
install-game appid:
    bin/run-steam-game.sh --appid {{appid}} --install-only

[doc('Show Steam/depot/launch facts for an app id')]
status-game appid:
    bin/run-steam-game.sh --appid {{appid}} --status

[doc('Run any Steam game through nativizer (just run-game 1279600 30)')]
run-game appid="1169040" timeout="30" *args: build-launcher
    set -- {{args}}; if [[ ${1:-} == "--" ]]; then shift; fi; \
    if [[ "{{appid}}" == "1169040" ]]; then \
      bin/run-necesse.sh --timeout "{{timeout}}" --nativizer {{launcher}} "$@"; \
    else \
      bin/run-steam-game.sh --appid "{{appid}}" --timeout "{{timeout}}" --nativizer {{launcher}} "$@"; \
    fi

[doc('Measure any Steam game (just measure-game 1279600 60 5)')]
measure-game appid="1169040" timeout="90" ignore="30": build-launcher
    if [[ "{{appid}}" == "1169040" ]]; then \
      NATIVIZER_MEASURE=1 NATIVIZER_IGNORE_START="{{ignore}}" NATIVIZER_FPS=auto \
        bin/run-necesse.sh --timeout "{{timeout}}" --nativizer {{launcher}}; \
    else \
      bin/run-steam-game.sh --appid "{{appid}}" --timeout "{{timeout}}" --nativizer {{launcher}} \
        --measure --ignore-start "{{ignore}}"; \
    fi

[doc('Songs of Syx Demo: run through nativizer (needs Steam)')]
run-syx timeout="30": build-launcher
    bin/run-steam-game.sh --appid 1279600 --timeout "{{timeout}}" --nativizer {{launcher}}

[doc('Songs of Syx Demo: measured run + report (needs Steam)')]
measure-syx timeout="60" ignore="5": build-launcher
    bin/run-steam-game.sh --appid 1279600 --timeout "{{timeout}}" --nativizer {{launcher}} \
      --measure --ignore-start "{{ignore}}"

[doc('Space Haven: run through nativizer (needs Steam)')]
run-spacehaven timeout="30": build-launcher
    bin/run-steam-game.sh --appid 979110 --timeout "{{timeout}}" --nativizer {{launcher}}

[doc('Space Haven: measured run + report (needs Steam)')]
measure-spacehaven timeout="60" ignore="5": build-launcher
    bin/run-steam-game.sh --appid 979110 --timeout "{{timeout}}" --nativizer {{launcher}} \
      --measure --ignore-start "{{ignore}}"

[doc('Eden Crafters: run the Windows depot through the native JVM (needs Steam + payloads)')]
run-eden timeout="60": build-launcher fetch-payloads
    bin/run-steam-game.sh --appid 2570210 --command './EdenCrafters.exe' \
      --timeout "{{timeout}}" --nativizer {{launcher}}

[doc('Eden Crafters: measured native run (needs Steam + payloads)')]
measure-eden timeout="90" ignore="20": build-launcher fetch-payloads
    bin/run-steam-game.sh --appid 2570210 --command './EdenCrafters.exe' \
      --timeout "{{timeout}}" --nativizer {{launcher}} --measure --ignore-start "{{ignore}}"

[doc('Measure the sim with marker FPS (needs a display)')]
measure-sim seconds="5" fps="30": build-sim build-launcher
    report="$(mktemp -d)"; swapper/target/release/nativizer --measure --json --ignore-start=1 \
      --fps=marker --fps-marker=SIM_FPS --report "$report" \
      run -- java -cp '{{sim_dist}}/lib/*' nativizer.sim.NecesseSim \
      --seconds {{seconds}} --fps {{fps}} --no-steam --no-audio; \
    echo "measurement report: $report/last-report.json" >&2

# Real depot through nativizer on Intel with measurement on (needs Steam).
# WARNS: the 30 s ignore-start skips menus/loading; raise it for a real soak.
[doc('Real depot through nativizer, measured observation mode (needs Steam)')]
measure-intel timeout="90": build-launcher
    NATIVIZER_MEASURE=1 NATIVIZER_IGNORE_START=30 NATIVIZER_FPS=auto \
      bin/run-necesse.sh --timeout "{{timeout}}" --nativizer {{launcher}}

# Same, with the forced host-JVM swap, to compare the measured swap path.
[doc('Real depot through nativizer, measured forced swap (needs Steam)')]
measure-swapped timeout="90" java="": build-launcher
    if [[ -n "{{java}}" ]]; then export NATIVIZER_JAVA="{{java}}"; fi; \
    NATIVIZER_MEASURE=1 NATIVIZER_IGNORE_START=30 NATIVIZER_FPS=auto NATIVIZER_FORCE_SWAP=1 \
      bin/run-necesse.sh --timeout "{{timeout}}" --nativizer {{launcher}}

# Re-print the last text or JSON measurement report.
[doc('Print the last measurement report (text; or use -- --json)')]
report *args: build-launcher
    set -- {{args}}; if [[ ${1:-} == "--" ]]; then shift; fi; {{launcher}} report "$@"

# Markdown table of the significant differences between two measurement reports.
# Usage: just compare-reports legacy.json native.json [--all]
[doc('Compare two measurement reports (just compare-reports legacy.json native.json)')]
compare-reports legacy native *args:
    python3 .clinerules/skills/benchmarking/scripts/compare.py {{legacy}} {{native}} {{args}}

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

# --- Remote target recipes -------------------------------------------------
# `tools/target/target.sh` drives any target: TARGET_HOST (default `frame`),
# TARGET_USER, TARGET_TIMEOUT, TARGET_LOCAL=1 for this container under qemu.
# `ODIN_*` variables still work as legacy aliases.

[doc('Probe the remote target (facts: OS, Steam, depot, sensors)')]
target-check appid="1169040":
    tools/target/target.sh check {{appid}}

[doc('Provision the pinned ARM64 Temurin JRE on the target')]
target-java:
    tools/target/target.sh provision-java

[doc('Build + deploy + run necesse-sim on the target (just target-sim -- --headless --no-steam --no-audio)')]
target-sim *args: build-sim
    set -- {{args}}; if [[ ${1:-} == "--" ]]; then shift; fi; tools/target/target.sh deploy-run -- "$@"

[doc('Run the ARM64 launcher on the target (default: version)')]
target-launcher *args: build-launcher-arm
    tools/target/target.sh launcher-run -- {{args}}

[doc('Run the real depot through nativizer on the target (just target-game 1169040 120)')]
target-game appid="1169040" timeout="120" *args: build-launcher-arm
    set -- {{args}}; if [[ ${1:-} == "--" ]]; then shift; fi; \
    TARGET_TIMEOUT={{timeout}} tools/target/target.sh game-run --appid {{appid}} -- "$@"

# Capture a suspected FEX-Emu bug on the target: FEX's own log, the game's
# stdout/stderr and machine metadata land in ~/.local/state/nativizer/fex/ on
# the device. Pass jit|tso|thunks as the third argument for the isolation test.
#
#   just target-fex-debug 1169040 120
#   just target-fex-debug 1169040 120 tso
[doc('Target: capture FEX debug logs (just target-fex-debug 1169040 120 [jit|tso|thunks])')]
target-fex-debug appid="1169040" timeout="120" test="": build-launcher-arm
    test="{{test}}"; \
    if [[ -n "$test" && "$test" != "none" ]]; then \
      export GAME_NATIVIZER_ARGS="--measure --fex-debug=$test"; \
    else \
      export GAME_NATIVIZER_ARGS="--measure --fex-debug"; \
    fi; \
    TARGET_TIMEOUT={{timeout}} tools/target/target.sh game-run --appid {{appid}}

# Same, but with the fake Steamworks JNI (steam-stub/) so a game that insists
# on Steamworks can be looked at/measured without the ARM64 pair. No Steam
# features. `just build-steam-stub` must have run and the payload must be
# installed for the target architecture.
[doc('Run the depot with the fake Steamworks JNI (no Steam features)')]
target-game-stub appid="1169040" timeout="120" *args: build-launcher-arm
    set -- {{args}}; if [[ ${1:-} == "--" ]]; then shift; fi; \
    GAME_NATIVIZER_ARGS="--measure --steam-stub" TARGET_TIMEOUT={{timeout}} \
      tools/target/target.sh game-run --appid {{appid}} -- "$@"

# Cross-build the ARM64 launcher and run it on the target. With TARGET_LOCAL=1
# (or the legacy ODIN_LOCAL=1) it runs under qemu-aarch64-static in this
# container instead of over ssh.
#
#   TARGET_LOCAL=1 just run-n-arm     # qemu smoke test here
#   just run-n-arm                    # ssh frame: `nativizer version`
#   just run-n-arm env                # on the device
[doc('Run the ARM64 launcher: qemu locally (TARGET_LOCAL=1) or on TARGET_HOST')]
run-n-arm *args: build-launcher-arm
    tools/target/target.sh launcher-run -- {{args}}
