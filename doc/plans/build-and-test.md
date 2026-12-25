# Build & Test Guide (Intel workstation -> ARM64 target)

How to build `necesse-sim` and the `nativizer` launcher, run them on the Intel
dev machine, and deploy/run them on the ARM64 test target (Odin 3 / Armada OS).

Status: valid as of 2026-12-12. Verified inside the repo **devcontainer**
(`.devcontainer/`); the target section is written but not yet executed because
the Odin 3 has not arrived.

## 1. Environment rules (recap)

* **Run everything in the devcontainer.** `.devcontainer/` carries the JDK,
  Rust, aarch64 cross toolchain, qemu and the SSH harness tools. A shell inside
  it shows `REMOTE_CONTAINERS=true` and the repo at `/workspaces/nativizer`;
  the commands below run as written.
* **Never install packages on the Bazzite host**, and do not use the retired
  `ubuntu-dev2` distrobox. Durable tooling goes into `.devcontainer/Dockerfile`
  and the image is rebuilt; for a one-off investigation `sudo apt-get install -y
  …` inside the running container is fine (user-approved 2026-12-22, `sudo`
  works passwordless here). See `.clinerules/environment-rules.md`.
* The repo is bind-mounted, so build outputs and the Gradle cache persist
  across container restarts.
* Container `/tmp` is a tmpfs: LWJGL's extraction dir is re-created on every
  launch, so do not keep anything durable there.
* **Steam is not in the image.** If a run needs the real client, install it on
  demand with `install-steam.sh` (in `bin/`, already on `PATH`), then `steam`
  and log in once. It is intentionally not part of `.devcontainer/Dockerfile`.

## 2. Verified toolchain

| Tool | Where | Version |
| --- | --- | --- |
| `java` / `javac` | devcontainer image | Temurin **17** (games' 17.0.21.1 line) |
| Gradle | repo wrapper | **9.7.1** (`probes/necesse-sim/gradlew`) |
| `rustc` / `cargo` | devcontainer image | **1.96.0** |
| `aarch64-linux-gnu-gcc` | devcontainer image | gcc **13.3.0** (Ubuntu noble) |
| `qemu-user-static` | devcontainer image | `qemu-aarch64-static` for ARM64 smoke tests |
| `qemu-aarch64` | host | 11.1.3 (also usable with `-L`) |
| rust target | devcontainer image | `aarch64-unknown-linux-gnu` |
| `python3` / `pip3` | devcontainer image | **3.12** (`python3-venv` available) for throw-away scripts |

These are the relevant lines from `.devcontainer/Dockerfile` if you need to
rebuild or audit the image:

```bash
apt-get install -y temurin-17-jdk \
  gcc-aarch64-linux-gnu g++-aarch64-linux-gnu binutils-aarch64-linux-gnu \
  qemu-user-static python3 python3-pip python3-venv
rustup target add aarch64-unknown-linux-gnu
```

### 2.1 `just` shortcuts

The repo root has a `Justfile` (`just` 1.59 is in the image; `just --list`
shows the recipes). It wraps the commands used below:

| Recipe | Does |
| --- | --- |
| `just test` | PII guard, `cargo fmt --check`/`clippy`/`test`, sim `installDist` + a headless run, `shellcheck` |
| `just build-sim` / `just build-launcher` / `just build-launcher-arm` | the three builds (section 3 and 5) |
| `just build-steam-stub` | fake Steamworks JNI for `nativizer --steam-stub` (aarch64 + x86_64) |
| `just build-steamworks4j` | real ARM64 pair (pinned upstream clone + SDK 1.64; needs network) |
| `just build-steamworks-spacehaven` / `just build-steamworks-osaris` | upstream 1.10.0 pair / Eden's 1.9.0 + 17 networking natives |
| `just fetch-payloads` | LWJGL 3.3.3/3.4.1 + LibGDX 1.12.1 + Matrix4 shadow (arm64 + x64) |
| `just run-n-intel [SECS] [game args]` | the real depot through nativizer, observation mode (section 4) |
| `just run-n-swapped [SECS] [JAVA] [game args]` | the same with `NATIVIZER_FORCE_SWAP=1` and an optional `NATIVIZER_JAVA` |
| `just run-n-arm [args]` | cross-build, then run the aarch64 launcher on the device (qemu with `TARGET_LOCAL=1`) |
| `just measure-sim [SECS] [FPS]` | measure the sim with its `SIM_FPS` markers (needs a display) |
| `just measure-intel [SECS]` / `just measure-swapped [SECS]` | measured real depot runs (Steam needed) |
| `just report [-- --json]` | re-print the last measurement report |
| `just games` | list the verified profiles (Necesse, Songs of Syx Demo, Space Haven) |
| `just install-game APPID` / `just status-game APPID` | install / inspect any Steam app |
| `just run-game APPID [SECS]` / `just measure-game APPID [SECS] [IGNORE]` | generic run/measure |
| `just run-syx [SECS]` / `just measure-syx [SECS] [IGNORE]` | Songs of Syx Demo shortcuts |
| `just run-spacehaven [SECS]` / `just measure-spacehaven [SECS] [IGNORE]` | Space Haven shortcuts |
| `just run-eden [SECS]` / `just measure-eden [SECS] [IGNORE]` | Eden Crafters (Windows depot → native JVM) shortcuts |
| `just install-native-overrides` | copy the repo payloads into `~/.local/share/nativizer/{payloads,native-overrides}` |

The recipes assume the devcontainer; `run-n-intel`/`run-n-swapped` need a
running, logged-in Steam client with the depot installed.

## 3. Build `necesse-sim`

```bash
cd probes/necesse-sim && ./gradlew --console=plain installDist
```

The build resolves `steamworks4j-1.10.2-FAIR.jar` from
`probes/necesse-sim/libs/`, `-PnecesseDir=<install>`, `$NECESSE_DIR`, or a
default Steam path (in that order). Check which one won:

```bash
cd probes/necesse-sim && ./gradlew -q printSteamworksJar
```

Distribution: `probes/necesse-sim/build/install/necesse-sim/lib/` contains the
sim jar, the FAIR jar, the LWJGL jars and **both** `natives-linux` and
`natives-linux-arm64` natives jars.

## 4. Run on the Intel dev box

```bash
cd probes/necesse-sim

# facts + classpath precedence, no window/audio
java -cp "build/install/necesse-sim/lib/*" nativizer.sim.NecesseSim \
    --headless --no-steam --no-audio

# window + GL + gamepads + OpenAL (uses the host X11/Wayland session)
java -cp "build/install/necesse-sim/lib/*" nativizer.sim.NecesseSim \
    --seconds 2 --audio-seconds 0.3 --gamepad-seconds 0.5

# Steamworks baseline: install and log in to Steam first (see below), then:
SteamAppId=1169040 SteamGameId=1169040 java \
    -cp "build/install/necesse-sim/lib/*" nativizer.sim.NecesseSim \
    --headless --no-audio --steam-optional
```

Expected output (captured on the original Intel workstation with a Steam client):

```text
GL_RENDERER=...  GL_VERSION=4.6 (Compatibility Profile) ...
SIM_RESULT steam=PASS (init ok, initEx=OK)
SIM_RESULT extraction=PASS (4 natives extracted to /tmp/lwjgl_<user>/3.4.1+2/x64)
SIM_RESULT overall=PASS exit=0
```

`SIM_RESULT extraction=PASS` with `matches=true` is the important one: it proves
the LWJGL extraction directory, not the Steam depot, supplies the natives.

Fault injection:

```bash
java -cp "build/install/necesse-sim/lib/*" nativizer.sim.NecesseSim \
    --headless --no-audio --crash-early      # exit 139
java -cp "build/install/necesse-sim/lib/*" nativizer.sim.NecesseSim \
    --headless --no-audio --bad-jni          # exit 20, UnsatisfiedLinkError
java -cp "build/install/necesse-sim/lib/*" nativizer.sim.NecesseSim \
    --headless --no-audio --steam-init-fail  # hangs; kill it
```

### The real game (`bin/run-necesse.sh`)

`necesse-sim` mirrors the stack; this runs the **unmodified** Steam depot, with
the depot's own JRE, LWJGL and FAIR Steamworks JNI, using the launch contract
from `doc/plans/target-spec-necesse.md` §1.2/§1.3. It is the ground truth any
ARM64 swap has to reproduce, and it needs Steam running and logged in (the
account must own the app).

```bash
bin/run-necesse.sh --status            # Steam root, install state, buildid, display
bin/run-necesse.sh --dry-run           # resolved env + exact java command
bin/run-necesse.sh --timeout 90        # install if needed, run 90 s, then stop
bin/run-necesse.sh --install-only      # only fetch/update the depot
bin/run-necesse.sh --datadir /tmp/necesse-saves   # isolated save/config root
bin/run-necesse.sh --via-steam         # Steam's own launch config instead
bin/run-necesse.sh -- -disablemods     # extra game args go after `--`
```

Missing depot? The script asks the running client to install it
(`steam steam://install/1169040`) and waits up to `NECESSE_INSTALL_TIMEOUT`
(default 1800 s), printing download state every 30 s. Nothing inside
`steamapps/common/` is ever written.

Verified in the devcontainer on 2026-12-12 (build 27112537, Radeon 8060S /
Mesa 25.2.8, GL 4.6):

```text
  OS arch: amd64
  Java version: 17.0.21.1
  LWJGL version: 3.4.1+2
  Natives path: INTERNAL
  Started client on version 1.4.0 build 27112537 with authentication <redacted>
  Found 2 subscribed items from Steam Workshop
NECESSE_RUN appid=1169040 buildid=27112537 steam=ok exit=124 ran=90s verdict=PASS
```

`verdict=PASS` means the depot reached an **authenticated** Steamworks client —
not that a human played it. The exit status only matters until that point: a
clean quit (`exit=0`), a `--timeout` stop (`exit=124`) and Steam's
`pipes.cpp ... Fatal assert` when a window is closed abruptly all pass, as long
as the client-start line is in the log.

Logs: the game writes `~/.config/Necesse/latest-log.txt` (or
`<datadir>/latest-log.txt`); the console copy is kept in
`~/.local/state/nativizer/necesse-run/`. **Both contain your SteamID** — they are
runtime artifacts and must never be pasted into the repo
(`.clinerules/privacy-rules.md`).

## 5. Build the Rust launcher (`swapper/`)

The launcher is std-only (no crates), so builds are fast and reproducible.

Native (x86_64) build and checks:

```bash
cd swapper
cargo fmt --check
cargo clippy --all-targets
cargo test
cargo run -- fingerprint --steam-root "$HOME/.steam/steam"
```

Against the installed game this prints (abridged):

```text
appid=1169040
buildid=27112537
jre_version=17.0.21.1+2
jre_arch=x86_64
lwjgl_version=3.4.1
steamworks4j=1.10.2-FAIR
main_class_present=true
depot=linux-x86_64
match=true
decision=swap
```

`match=true` means the install matches every pin in the Target Spec; `decision`
is what the wrapper will do (`swap`, `already-native`, or one of the
`fallback-*` values).

### Run the launcher (`nativizer %command%`)

The wrapper takes the exact command Steam would have run. On x86_64 it observes
by default; the swap needs `NATIVIZER_FORCE_SWAP=1`. On aarch64 it swaps by
default and falls back on failure.

```bash
# observation: print facts, then exec the depot JVM untouched
swapper/target/release/nativizer \
  "$HOME/.steam/steam/steamapps/common/Necesse/jre/bin/java" -version

# forced JVM swap on Intel (real game command shape; run from the install dir)
cd "$HOME/.steam/steam/steamapps/common/Necesse"
NATIVIZER_FORCE_SWAP=1 /workspaces/nativizer/swapper/target/release/nativizer \
  ./jre/bin/java -XX:+UseG1GC -Xmx4G -jar Necesse.jar

# the sim through the wrapper (headless, no Steam)
NATIVIZER_FORCE_SWAP=1 swapper/target/release/nativizer \
  "$HOME/.steam/steam/steamapps/common/Necesse/jre/bin/java" \
  -cp 'probes/necesse-sim/build/install/necesse-sim/lib/*' \
  nativizer.sim.NecesseSim --headless --no-audio --no-steam

# watchdog/marker behaviour: kill on `Could not load platform` instead of hanging
NATIVIZER_FORCE_SWAP=1 NATIVIZER_NO_FALLBACK=1 swapper/target/release/nativizer \
  "$HOME/.steam/steam/steamapps/common/Necesse/jre/bin/java" \
  -cp 'probes/necesse-sim/build/install/necesse-sim/lib/*' \
  nativizer.sim.NecesseSim --headless --no-audio --steam-init-fail=hang
```

Facts land on stderr as `nativizer: key=value` and in
`~/.local/state/nativizer/last-run.log`; fallbacks append to
`last-fallback.log`. The real Intel depot can be exercised through the wrapper
with `bin/run-necesse.sh --nativizer swapper/target/release/nativizer`.

### Second target: Songs of Syx Demo

The demo (appid `1279600`, build `21240577`) is a fat `SongsOfSyx.jar` with a
bundled Java 21 and per-platform LWJGL natives (including `linux/arm64`), plus a
Packr `songsofsyx` launcher and `config.json`
(`mainClass=init.MainLaunchLauncher`, `vmArgs=["-Xmx1G"]`). The launcher is
inspection-driven, so no game-specific flag is needed:

```bash
just install-game 1279600
just status-game 1279600
nativizer fingerprint --appid 1279600
just run-syx 20                     # observation (x86_64)
just measure-syx 20 5               # observation + report
```

On Intel, prove the Packr substitution with the demo's own Java 21 (the host
JDK 17 is too old for the profile):

```bash
G="$HOME/.steam/steam/steamapps/common/Songs of Syx Demo"
NATIVIZER_FORCE_SWAP=1 NATIVIZER_JAVA="$G/jre/bin/java" \
  bin/run-steam-game.sh --appid 1279600 --timeout 15 \
  --nativizer swapper/target/release/nativizer --measure --ignore-start 5
```

Expected facts: `decision=swap`, `launcher=packr`, `required_java=21`,
`java_major=21`, `packr_launcher=./songsofsyx`, `main_class=init.MainLaunchLauncher`,
FPS ≈ 60. Unknown app ids are inspect-only on ARM (`unverified-profile`) unless
`NATIVIZER_FORCE_SWAP=1`.

### Third target: Space Haven (LibGDX)

Space Haven (appid `979110`, build `23680735`) is a fat `spacehaven.jar` with
LibGDX `1.12.1`, LWJGL `3.3.6` and Linux ARM64 natives (`libgdxarm64.so`,
`libgdx-freetypearm64.so`, `linux/arm64/org/lwjgl/*`). It ships Zulu Java 8 and
a Packr `spacehaven` launcher (`mainClass=fi.bugbyte.spacehaven.steam.SpacehavenSteam`,
`vmArgs=["-Xmx4G"]`). The profile requires Java 17.

`MainClass.loadNativesExtracted()` disables LibGDX's loader and asks LWJGL for
`gdx64`/`gdx-freetype64`, so on ARM nativizer stages
`swapper/native-overrides/libgdx/1.12.1/linux-arm64/` with those aliases and
prepends the cache to `-cp`/`java.library.path`:

```bash
just status-game 979110
nativizer fingerprint --appid 979110
just measure-spacehaven 20 5                     # observation
NATIVIZER_FORCE_SWAP=1 just measure-spacehaven 20 5   # host-JVM mechanism proof
```

Observed on Intel: `profile=Space Haven`, `framework=libgdx`,
`libgdx_version=1.12.1`, `libgdx_arm64_bundled=true`, observation
`fps≈120.6`, RSS ≈1012 MB; forced swap `decision=swap`, host Java 17,
`fps≈120.8`, RSS ≈718 MB. The bundled Steamworks4j is `1.10.0` x86-only; an
ARM64 pair is still required for Steam features on the device.

### Measurement runs

Measurement is on by default for supervised launches, and `just test` includes a
headless smoke assertion on the JSON report. Manual runs:

```bash
just measure-sim 5 30        # windowed sim, marker FPS, JSON on stdout
just measure-intel 90        # real depot, observation, 30 s warm-up
just measure-swapped 90      # real depot, forced host-JVM swap
swapper/target/release/nativizer report --json
```

The devcontainer image installs Ubuntu's `mangohud` (0.6.9.1, amd64) so the FPS
path is real on Intel; nativizer preloads `libMangoHud_dlsym.so` and
`libMangoHud.so` (0.6.x needs the dlsym shim first) and reads the CSV under
`~/.local/state/nativizer/measure/`. On the device use Armada's MangoHud
package, or `--fps-marker=...` for the sim. Reports are runtime artifacts; do
not commit them (`argv` may contain your `-datadir` path and the game log has
your Steam identity).

`bin/run-necesse.sh` also accepts `--measure`, `--no-measure` and
`--ignore-start SECS`; it prints the report paths after the verdict.

### Cross-compile for ARM64

`swapper/.cargo/config.toml` already points the target at
`aarch64-linux-gnu-gcc`:

```bash
cd swapper
cargo build --release --target aarch64-unknown-linux-gnu
ls -lh target/aarch64-unknown-linux-gnu/release/nativizer   # ~325 KB, stripped
```

Smoke-test the ARM64 binary under qemu (the aarch64 sysroot comes from
`gcc-aarch64-linux-gnu`):

```bash
cd swapper
qemu-aarch64-static -L /usr/aarch64-linux-gnu \
  ./target/aarch64-unknown-linux-gnu/release/nativizer version
# -> nativizer 0.1.0
```

The same command can run `fingerprint --steam-root "$HOME/.steam/steam"` against
the x86 depot to exercise the parsers end-to-end on ARM64. `just run-n-arm`
does all of the above (build + qemu run, artifacts in `artifacts/target/`);
`TARGET_LOCAL=1 just run-n-arm env` exercises the argument path.

Static musl builds (`aarch64-unknown-linux-musl` + `+crt-static`) are an option
if glibc version coupling on Armada ever becomes a problem. Armada is glibc
based, so the default build links glibc dynamically; musl is unvalidated so far.

## 6. Deploy and run on the ARM64 target

### 6.1 SSH setup (once)

```bash
ssh-keygen -t ed25519 -C nativizer   # if you do not have a key yet
ssh-copy-id steamos
```

`~/.ssh/config`:

```sshconfig
Host frame
    HostName frame
    User steamos
    ServerAliveInterval 5
```

Then:

```bash
tools/remote/nativizer-target.sh check
```

This prints the device facts the wrapper cares about: OS, kernel, `uname -m`
(must be `aarch64`), the ARM64 `java`, the Steam root, `sdkarm64`, the Necesse
depot and buildid, the DRM nodes, Gamescope/MangoHud, and the Mesa variables.
Everything is saved under `artifacts/target/<timestamp>-check/facts.txt`.

### 6.2 The sim

```bash
# build + deploy + run, default args (--steam --seconds 5)
tools/remote/nativizer-target.sh deploy-run

# explicit args; -- separates target.sh options from sim options
tools/remote/nativizer-target.sh deploy-run -- --steam --seconds 10 --fullscreen --require-gamepad

# the FEX baseline: the game's own x86 JRE and jars
SIM_RUNTIME=depot SIM_MODE=depot tools/remote/nativizer-target.sh deploy-run -- --headless --no-steam

# verify the steam-init hang is detected
TARGET_TIMEOUT=20 tools/remote/nativizer-target.sh run -- --steam-init-fail
```

Artifacts (`console.log`, `exit-code`, `result.json`, `last-run/`) land in
`artifacts/target/`. `tools/remote/nativizer-target.sh logs` tails the newest run.

### 6.3 The launcher binary

```bash
just run-n-arm                 # build + rsync + `nativizer version`, artifacts kept
just run-n-arm env             # any nativizer subcommand
TARGET_LOCAL=1 just run-n-arm    # same flow in this container, via qemu
```

The recipes call `tools/remote/nativizer-target.sh launcher-run`, which copies
`swapper/target/aarch64-unknown-linux-gnu/release/nativizer` to
`$TARGET_WORKDIR/nativizer/` and runs it with a timeout (`TARGET_TIMEOUT`), keeping
`console.log`/`exit-code` under `artifacts/target/<timestamp>-launcher/`. In
`TARGET_LOCAL=1` mode the binary is run from the repo through
`qemu-aarch64-static`. The equivalent manual steps are:

```bash
ssh frame 'mkdir -p ~/nativizer/bin'
rsync -a swapper/target/aarch64-unknown-linux-gnu/release/nativizer \
  frame:~/nativizer/bin/
ssh frame '~/nativizer/bin/nativizer version && \
          ~/nativizer/bin/nativizer fingerprint'
```

The launcher is not wired into Armada/Steam system configuration yet. The
supported invocation is the per-game Steam launch option
(`nativizer %command%`); a chain from
`/usr/libexec/armada/armada-game-launch` comes with Armada integration. Logs
live in `~/.local/state/nativizer/`, and on ARM64 the runtime is resolved from
`~/.local/share/nativizer/runtimes/*/bin/java` (or `NATIVIZER_JAVA`).

### 6.4 Running inside Game Mode

The sim opens a GLFW window, so it can be run from the desktop session or from
Game Mode. For scanout work, run it inside the Gamescope session (Steam's
"add a non-Steam game" pointing at the deployed `bin/necesse-sim` script, or
`gamescope -f -- ./bin/necesse-sim ...`) and inspect `drm_info` in parallel:

```bash
ssh frame 'drm_info | head -60'
```

Remember: no nested Gamescope, and strip `LD_PRELOAD` (the harness does).

### 6.5 The Steam Frame (current target)

The Frame runs SteamOS with gamescope in Game Mode and has **no system JVM**;
the depot's JRE is x86 and cannot be executed from a plain ssh shell (no
`binfmt_misc` handler). Use the provisioned ARM64 runtime instead:

```bash
just target-check                 # facts: aarch64, Steam, app-dir, sensors
just target-java                  # Temurin 17 aarch64 -> ~/.local/share/nativizer/runtimes/
just target-launcher -- version
just target-launcher -- fingerprint --appid 1169040

# headless first, then on the gamescope display (:1 is Steam's game display)
just target-sim -- --headless --no-steam --no-audio
SIM_DISPLAY=:1 SIM_XDG_RUNTIME_DIR=/run/user/1000 \
  just target-sim -- --no-steam --no-audio --seconds 20

# the real depot through nativizer (%command% semantics)
GAME_DISPLAY=:1 GAME_XDG_RUNTIME_DIR=/run/user/1000 just target-game 1169040 120

# same, but with the fake Steamworks JNI (steam-stub/; no Steam features):
just build-steam-stub
GAME_DISPLAY=:1 GAME_XDG_RUNTIME_DIR=/run/user/1000 just target-game-stub 1169040 45

# the real ARM64 Steamworks pair (first build needs network for the SDK/jnigen):
just build-steamworks4j
just install-native-overrides          # or rsync native-overrides/ to the device
GAME_DISPLAY=:1 GAME_XDG_RUNTIME_DIR=/run/user/1000 just target-game 1169040 60
# expect `steamworks_lib_kind=override`, SteamAPI_Init loading
# .../Steam/linuxarm64/steamclient.so, Workshop items + mods
```

On the Frame the measurement report uses the gamescope stats pipe
(`fps` + `focus=<appid>`) instead of injecting MangoHud, CPU temperature from
the hottest `cpu*`/`cpuss*` thermal zone, GPU clock from
`/sys/class/devfreq/3d00000.gpu`, and SoC power from the `max34417` rails.
Details and the remaining blockers (ARM64 `libsteamworks4j.so`, ARM64 LWJGL
natives) are in `doc/plans/steamframe.md`.

## 7. On-device validation checklist

Run these in order on a new target; each one has an artifact directory.

| # | Command | Pass criteria |
| --- | --- | --- |
| 1 | `tools/remote/nativizer-target.sh check` | `machine aarch64`, ARM64 `java`, `app-dir` + `app-buildid=27112537`, `sdkarm64` present, `/dev/dri` non-empty |
| 2 | `tools/remote/nativizer-target.sh deploy-run -- --headless --no-audio --steam` | `SIM_RESULT steam=PASS` with SteamID/AppBuildId 27112537 |
| 3 | `deploy-run -- --seconds 10 --fullscreen --gamepad-seconds 5` | `window/gl/gamepad/audio=PASS`; GL_RENDERER is Freedreno or Zink |
| 4 | `ssh frame 'drm_info'` while (3) runs | direct scanout of the sim's buffer |
| 5 | `TARGET_TIMEOUT=20 run -- --steam-init-fail` | exit 124, log ends at the `SIM_FAULT` hang marker |
| 6 | `SIM_RUNTIME=depot SIM_MODE=depot deploy-run -- --headless --no-steam` | FEX baseline; compare startup time and CPU |
| 7 | `SIM_MODE=depot SIM_PREEXTRACT=<arm64 .so dir> run -- --steam` | natives load from the pre-populated directory, not the depot |

Still blocked until the aarch64 `libsteamworks4j.so` is built: step 2/7 with
`--steam` will fail with an `UnsatisfiedLinkError` from the FAIR jar's x86
natives. That is the next Phase 1 task.

## 8. Troubleshooting

| Symptom | Likely cause / fix |
| --- | --- |
| `java: command not found` in local mode | You are outside the devcontainer; open the repo in the container (`.devcontainer/`) or rebuild it |
| Gradle wants to download a distribution | The wrapper is pinned to 9.7.1 and the cache normally already has it; if not, allow network once |
| `steamworks4j 1.10.2-FAIR not found` at build time | Install the game, or `cp` the jar into `probes/necesse-sim/libs/`, or pass `-PnecesseDir=` |
| `glfwInit()` fails in the container | No display passed through; use `--headless`, or start the container with the X11 mounts from `devcontainer.json` |
| `classpath=FAIL (lwjgl=absent)` | Wrong arch or the natives jars are missing from `build/install/.../lib`; rebuild |
| `extraction=FAIL ... Steam depot` | A native was loaded from `steamapps/`; do not proceed, the swap is writing into the depot |
| `SteamAPI.init=false` | Steam client not running/logged in: run `install-steam.sh`, start `steam`, log in once (see `.devcontainer/README.md`) |
| `run-necesse.sh` hangs at `asking Steam to install` | The client is logged out or the account does not own appid 1169040; log in on the client window, or raise `NECESSE_INSTALL_TIMEOUT` |
| `../common/pipes.cpp ... Fatal assert` a second or two after `Started client` | The Steam client dropped the game's IPC pipe (app not tracked, e.g. client restarted or stale mobile session in a container). Restart/re-login the client, or use `--via-steam`; the game had already authenticated, so this is a Steam-side teardown, not a game/JNI bug |
| `Failed to create /var/home for shader cache (Permission denied)` | Mesa fell back to an unwritable path; harmless. `run-necesse.sh` sets `MESA_SHADER_CACHE_DIR` when `steamapps/shadercache/<appid>` exists |
| `SIM_RUN_EXIT=124` | The timeout killed it: expected for `--steam-init-fail`; otherwise raise `TARGET_TIMEOUT` or check for a dialog |
| `ssh: Permission denied (publickey)` | `ssh-copy-id`; `TARGET_SSH_OPTS` deliberately runs in `BatchMode` |
| Long deploy times | The distribution is ~7 MB; check Wi-Fi, or rsync once and use `run` |

## 9. What cannot be validated off-device

* FEX-Emu behaviour, the ARM64 Steam client, `steamclient.so` ABI/interface
  matching, and real `SteamAPI.init()` on Armada.
* Gamescope direct scanout, Gamescope environment pollution, MangoHud.
* Freedreno vs. Zink/Turnip rendering, Adreno 740/830 UBWC modifier issues.
* Steam Input / InputPlumber virtual-controller naming and Steam's
  `SDL_GAMECONTROLLER_*` filters.
* Actual frame times and wattage. qemu is not a performance measurement.

## 10. Next steps

1. Build `libsteamworks4j.so` for aarch64 from steamworks4j 1.10.2 source,
   linked against Valve's SDK 1.64 ARM64 `libsteam_api.so`; diff its `Java_*`
   exports against `doc/plans/recon/steamworks4j-1.10.2-FAIR.x86_64.jni-symbols.txt`.
2. Ship the pair as `SIM_PREEXTRACT` natives (or a shadow jar) and re-run the
   sim with `--steam` on the device.
3. Add the watchdog/fallback to `swapper/` and drive it from
   `tools/remote/nativizer-target.sh` using the fault-injection flags.
4. Add CI for the parts that do not need a device (Rust tests, sim build,
   fingerprint against a mock depot); the devcontainer is already in place for
   the job.


