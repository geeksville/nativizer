# nativizer user guide

`nativizer` lets a bytecode-based Steam game run on a native runtime instead of
under x86 emulation. This guide covers installing it, adding it to a Steam game
and understanding what it logs.

## What it does today

The current build (Phase 1.5) proves the swap mechanism on an **Intel** host and
is ready to attempt the real ARM64 swap on a handheld. One component is
substituted: the **JVM**.

| Your CPU | Default behaviour | With `NATIVIZER_FORCE_SWAP=1` |
| --- | --- | --- |
| x86_64 (Intel/AMD) | Fingerprints the game, prints what it found, then runs Steam's original command untouched. **Nothing is replaced.** | Replaces Steam's bundled JRE with the JVM from your system (for example Temurin 17). Same architecture, so this proves the mechanism, not the performance win. |
| aarch64 (ARM64 handheld) | Replaces the game's x86_64 JRE with an ARM64 runtime, then watches for early failures and re-runs the original command if anything is wrong. | Same swap with extra diagnostics and no automatic fallback, for debugging. |

The game's files are never modified. All logs and runtimes live in your own
directories, so Steam's "verify integrity of game files" stays a no-op and
removing the launch option fully reverts everything.

## Requirements

- A Steam game that is just bytecode plus native libraries. Verified profiles
  today: **Necesse** (appid `1169040`, build `27112537`, Java 17, LWJGL 3.4.1,
  Steamworks), the **Songs of Syx demo** (appid `1279600`, Java 21, Packr
  launcher, bundled LWJGL with arm64 natives) and **Space Haven** (appid
  `979110`, Java 17, Packr launcher, LibGDX 1.12.1 with bundled Linux ARM64
  natives). Unknown Java games are fingerprinted and measured, but stay
  inspect-only on ARM until a profile is verified.
- On ARM64: an ARM64 Steam client (Armada OS) and an ARM64 runtime in nativizer's
  runtime directory (see [ARM64 runtimes](#arm64-runtimes)). The runtime must be
  at least the profile's Java major (17 for Necesse and Space Haven, 21 for
  Songs of Syx).
- The `nativizer` binary somewhere on your `PATH`, e.g.
  `~/.local/bin/nativizer`. No root, no installation into the game folder.

## Inspecting a game

The launcher identifies the app from `SteamAppId`/`SteamGameId` (set by Steam)
or `--appid`, then reads the install facts instead of assuming a title:

```bash
nativizer fingerprint --appid 1169040
nativizer fingerprint --appid 1279600
nativizer fingerprint --game-dir "/path/to/Some Game" --appid 123456
```

Key lines: `profile`, `verified`, `launcher` (`java` or `packr`), `main_jar`,
`main_class`, `lwjgl_bundled`, `jre_arch`, `depot`, `match`, `decision`. For a
Packr game it also prints `packr_classpath`/`packr_vmargs` from `config.json`.
A verified `match=true` profile may swap on ARM; unknown apps print
`verified=false` and stay inspect-only there.

## Profiles and unknown games

A profile pins the contract (`buildid`, LWJGL/steamworks4j versions, main
jar/class, required Java major). A mismatch falls back rather than “trying
anyway”. Unknown app ids get the generic Java treatment: fingerprint, observation
and measurement work, but the ARM swap is refused (`unverified-profile`) unless
`NATIVIZER_FORCE_SWAP=1`; that is deliberate so a game update cannot silently
produce a broken native launch. `nativizer env` lists the known profiles.

Native **Packr** launchers are handled without a game-specific command: if the
launch argv is `./songsofsyx` (or similar) and the game ships a
`config.json` with `mainClass`/`classPath`, the swap runs
`<runtime>/bin/java <vmArgs> -cp <classPath> <mainClass>` from the install dir.
Observation mode still runs the original launcher untouched.

**LibGDX** profiles (Space Haven) get the same Packr treatment, plus a native
override. Space Haven's `MainClass` disables LibGDX's arch-aware loader and asks
LWJGL for `gdx64`/`gdx-freetype64` by name, so the staged payload is aliased to
those names and prepended to `-cp`/`java.library.path`. Payloads now come from a
versioned registry (`~/.local/share/nativizer/payloads/<name>/<version>/<arch>`)
instead of per-library code: `bin/fetch-payloads.sh` downloads LibGDX 1.12.1's
ARM64/x64 natives (from `gdx-platform:natives-desktop`), LWJGL 3.3.3/3.4.1 and
the `Matrix4` class shadow, and `bin/install-native-overrides.sh` publishes them.
`NATIVIZER_PAYLOAD_DIR` points at an alternative tree; the older
`NATIVIZER_LIBGDX_LIBS`/`NATIVIZER_LWJGL_LIBS` still override one bundle.

**Windows-only Java** games use a different path. Eden Crafters' launcher embeds
its JVM and loads Steamworks from a cwd-relative `libs/`, so nativizer rebuilds
`<java> <vmArgs> -cp <patch>:<libs>:<game jar> <mainClass>` in a **run root**
(`~/.local/share/nativizer/run/<appid>/`, depot files symlinked, real `libs/`
and `patch/`), backfills `-Duser.language`/`-Duser.country`, and stages the
game's LibGDX 1.12.1/LWJGL 3.3.3/steamworks4j 1.9.0 payloads. The game's
`Matrix4` patch is handled by a class-shadow bundle, and the 17 custom
`SteamNetworkingSockets` natives by the `1.9.0-osaris` Steamworks build.

## Build it

Everything builds inside the repo devcontainer (see `doc/plans/build-and-test.md`).

```bash
# Intel / native
(cd swapper && cargo build --release)
# -> swapper/target/release/nativizer

# ARM64 (cross-build, validated under qemu)
(cd swapper && cargo build --release --target aarch64-unknown-linux-gnu)
# -> swapper/target/aarch64-unknown-linux-gnu/release/nativizer
```

Copy the binary wherever you keep tools:

```bash
install -Dm755 swapper/target/release/nativizer ~/.local/bin/nativizer
# one-time copy of the bundled ARM64 LibGDX override payload:
just install-native-overrides
```

## Use it with Steam

1. Open the game's **Properties → General → Launch Options**.
2. Enter:

   ```text
   nativizer %command%
   ```

   `%command%` is replaced by Steam with the exact command it would have run.
   nativizer either runs that command unchanged or substitutes the runtime
   inside it, keeping the working directory, JVM flags, `-jar Necesse.jar` and
   your own game arguments (including `-datadir`) intact.
3. Start the game. On Intel, nothing should change; that is the point of the
   observation mode. On ARM64 the game should start on the ARM64 runtime.

To revert, delete the launch option. Nothing else on disk was changed.

### Trying the swap on an Intel machine

Set the developer flag in the launch options:

```text
NATIVIZER_FORCE_SWAP=1 nativizer %command%
```

nativizer then runs the game's own command with the system JVM instead of the
JRE bundled in the Steam depot. In the logs you will see the original JVM
(`depot_java=.../jre/bin/java`) and the replacement (`java=/usr/lib/jvm/...`).

## Logs and diagnostics

nativizer writes two files under `~/.local/state/nativizer/`:

| File | Contents |
| --- | --- |
| `last-run.log` | Key/value facts for the most recent launch (overwritten each time): host architecture, command, fingerprint, decision, chosen runtime, child exit code. |
| `last-fallback.log` | One appended line per fallback, with the reason and the original command. |

The same facts are printed to stderr with a `nativizer:` prefix, so they also
appear in the Steam console log and in `bin/run-necesse.sh` output.

### `decision=` values

| Decision | Meaning |
| --- | --- |
| `inspect-only` | Observation mode (x86_64 without the force flag). The original command was executed untouched. |
| `swap` | A replacement runtime was used and the game was supervised. |
| `already-native` | The installed game already ships an ARM64 runtime; nothing to swap. |
| `fallback-<reason>` | The swap was skipped or abandoned and the original command was re-executed. |

Common fallback reasons:

| Reason | What to do |
| --- | --- |
| `no-jvm-in-command` | The command is not a Java launch; nativizer cannot substitute anything. |
| `version-mismatch` | The game build no longer matches the pinned versions (Steam updated the game). Wait for a profile update, or use the original launch command. |
| `fingerprint-failed` | The game directory could not be read; check that the launch option runs with the game's working directory. |
| `runtime-missing` / `host-jvm-missing` | No ARM64 runtime (or host JVM) was found. Install one, or set `NATIVIZER_JAVA`. |
| `runtime-too-old` | The selected JVM is older than the profile's Java major (e.g. Java 17 for a Java-21 game). Install a newer runtime. |
| `unverified-profile` | The app is a generic/unknown Java game. Add a verified profile, or use `NATIVIZER_FORCE_SWAP=1` for a developer experiment. |
| `runtime-arch-mismatch` | The selected JVM does not match the host CPU. |
| `failure-marker:<text>` | The game printed a known fatal startup message (for example `Could not load platform`); nativizer stopped it and re-ran the original command. |
| `early-exit:<code>` | The swapped game exited non-zero within the 10 s watchdog window. |
| `spawn-error` | The replacement JVM could not be started. |

## Measurements

Every launch nativizer supervises is measured by default. When the game exits
(or is stopped by `--timeout` / Steam), it prints a short report to stderr and
keeps the per-second series:

```text
== nativizer measurement: swap · 10 samples · steady state 9.2 s (first 20.0 s ignored)
   fps        29.5 avg   28.9 worst second   33.9 ms avg frame   [mangohud]
   cpu game   0.78 cores (2.4% of 32)   26.3 CPU-ms/frame
   ram        2.93 GB RSS (2.3% of 124.93 GB)   2.84 GB PSS
   cpu        70.6 °C avg   73.0 °C max   3.07 GHz avg   [k10temp]
   gpu        9% busy   24.7 W avg   63.0 °C   [amdgpu]
   power      24.7 W avg (gpu)
   energy     0.070 Wh   1.20 fps/W   0.836 J/frame
   report     ~/.local/state/nativizer/measure/last.csv
== end of measurement
```

What it captures (cheaply — `/proc`, `/sys`, the gamescope stats pipe and an
optional MangoHud CSV, no root): game CPU cores and CPU-ms/frame, RSS/PSS and
the game's approximate share of physical RAM, system CPU/PSI, CPU/GPU
temperatures, CPU/GPU power and clocks, battery watts and drain, framerate.
Missing sensors become `note:` lines, never launch failures.

### FPS

* **gamescope** (SteamOS handhelds): if `$XDG_RUNTIME_DIR/gamescope-stats/stats.pipe`
  exists, nativizer reads its `fps=`/`focus=` lines. `fps` is only trusted
  while `focus` matches `SteamAppId`/`SteamGameId`; the report records the
  focus coverage. `--fps=gamescope` forces it, `auto` prefers it.
* If a **host-architecture MangoHud** is installed, nativizer preloads it for
  the game (`no_display`, logging only) and reads its 1 Hz CSV. On Debian
  layouts it lives in `.../mangohud/`, on SteamOS/Arch flat in `/usr/lib`.
  Use `NATIVIZER_MANGOHUD_LIB=<path>` if it lives somewhere unusual.
* If the game can print its own frame rate (`SIM_FPS 59.8`), pass
  `--fps-marker=SIM_FPS`.
* Otherwise `fps` is `null` with a note. `--fps=off` disables every source
  (useful for a clean A/B baseline); `--fps=mangohud` requires MangoHud.

### Flags and files

| Flag | Meaning |
| --- | --- |
| `--measure` / `--no-measure` | force / disable measurement (default: on for supervised runs) |
| `--ignore-start SECS` | warm-up excluded from the summary (default 10; use 30–60 for a real save load) |
| `--json` | JSON report on stdout; the child's stdout is forwarded to stderr |
| `--report DIR` | report directory (default `~/.local/state/nativizer/measure`) |
| `--observe` | force observation mode on aarch64 (the FEX baseline) |
| `--interval SECS` | sample period (default 1) |
| `--fps auto\|gamescope\|mangohud\|marker\|off` | frame-rate source (default `auto`: gamescope → MangoHud → marker) |
| `--steam-stub` | replace the game's Steamworks JNI with the local no-op stub (`steam-stub/`); dev/demo only |
| `--fex-debug[=none\|jit\|tso\|thunks]` | force observation (never swap) and capture FEX-Emu's own log, the game's stdout/stderr and machine metadata under `<state>/fex/`; `jit`/`tso`/`thunks` add the FEX isolation override (see below) |
| `--fex-test MODE` | same as `--fex-debug=MODE` (implies the capture) |
| `--verbose` | one measurement line per sample on stderr |

Files (under the report dir): `last.csv` (per-second series, overwritten each
run), `last-report.txt`, `last-report.json` (also checkpointed every 15 s, so a
force-quit still leaves data) and `mangohud/<epoch>/` (raw MangoHud output).
`last-run.log` gains `measure_*` facts. To read the last report later:

```bash
nativizer report              # text
nativizer report --json       # JSON
```

On Intel, `--measure` observes the real depot; `NATIVIZER_FORCE_SWAP=1
--measure` measures the same-arch JVM swap. On ARM64, `--observe` (x86 depot JRE
under FEX) and the default swap use the same schema, so the delta is a `jq`/CSV
subtraction.

### Privacy

Reports are runtime artifacts: `argv` may contain your `-datadir` path, and the
game's own log has your Steam identity. Keep captured reports out of commits,
issues and docs (`.clinerules/privacy-rules.md`).

## Reporting a suspected FEX-Emu bug

If the game misbehaves only under the FEX path (the swap either fixes it or is
irrelevant), the bug is probably in FEX-Emu, not nativizer. `--fex-debug`
produces the bundle a FEX maintainer will ask for:

```bash
nativizer --fex-debug %command%
```

It **forces observation mode** (no runtime swap, so the original x86 command
stays on the FEX path), sets `FEX_SILENTLOG=0`, `FEX_OUTPUTLOG` and
`PROTON_LOG=1` (child only — never for Steam itself), and tees the game's
stdout/stderr. Everything lands in
`~/.local/state/nativizer/fex/<appid>-<epoch>/` (symlinked as `fex/last`):

| File | Contents |
| --- | --- |
| `fex.log` | FEX's own output (`FEX_SILENTLOG`/`FEX_OUTPUTLOG`) |
| `game-output.log` | the game's stdout + stderr |
| `env.txt` | app id, `uname -rm`, page size, kernel, `FEXGetConfig --version` and `--all-emu-info`, cwd, the FEX/Proton/Steam/`STEAM_COMPAT_*` environment (allowlisted), `~/.fex-emu/RootFS`, `vulkaninfo --summary` |
| `proton.log` | `~/steam-<appid>.log` when `PROTON_LOG=1` wrote a fresh one |
| `fex-app-config.json` | the per-launch `FEX_APP_CONFIG` (Armada OS writes one per run) |
| `hs_err_pid*.log` | JVM hard-crash files written in the game's cwd during the run |
| `run.log` | nativizer's launch facts (profile, game dir, decision, exit code) |
| `README.txt` | the isolation commands and what to attach to an issue |

The capture is raw runtime output: a game's own stdout can contain the Steam
persona and account id. Run `tools/redact-fex-capture.py <dir> <out>` before
attaching anything to a public issue (it redacts SteamID forms, the persona,
e-mail addresses and home paths, and reports what it changed).

MangoHud is **not** injected in this mode (`--fps=mangohud` opts back in), so
the run stays clean for a reproducer. `NATIVIZER_FEX_DIR=<dir>` moves the
capture root if the state dir is not writable from the FEX process. nativizer can
only configure the command *it* starts; if your launch route wraps nativizer
itself in FEX, put `FEX_SILENTLOG=0 FEX_OUTPUTLOG=<path>` in the surrounding
launch options instead.

### Proton / ARM64 SteamOS (the emulator lives inside Proton)

On ARM64 SteamOS the x86 emulator is not `/usr/bin/FEX`: Proton runs x86 code
through the wow64/arm64ec FEX **DLLs** (`libarm64ecfex`/`libwow64fex`). That
FEX ignores `FEX_*` environment variables *and* the on-disk
`share/fex-emu/Config.json`; Armada OS documents `FEX_APP_CONFIG` as the only
channel it reads. So:

- run nativizer **as the thing `armada-game-launch` execs**, not in front of it
  (`armada-game-launch <nativizer> --fex-debug --measure <steam-launch-wrapper>
  …`), so it starts with `FEX_APP_CONFIG` in its environment;
- when that file exists, `--fex-debug` merges `SilentLog`, `OutputLog` and the
  isolation keys into it, keeps a copy in the capture as `fex-app-config.json`
  and restores the launcher's version at exit;
- a `fex.log` that stays empty (`fex_log_bytes=0`, `fex_log_note`) means this
  FEX build does not open `OutputLog` at all. Its handful of startup lines then
  live in `proton.log`; `env.txt` still has the emulation info and the compat
  tool/FEX library hashes a maintainer needs.

### Isolate the FEX subsystem first

Rerun the same game through the same launch route with one override at a time:

| Test | Launch option | If the bug disappears |
| --- | --- | --- |
| JIT / block linking / regalloc | `nativizer --fex-debug=jit %command%` | JIT or register-allocation bug |
| strict x86 TSO ordering | `nativizer --fex-debug=tso %command%` | the game relies on x86 memory ordering |
| host-library thunks | `nativizer --fex-debug=thunks %command%` | bug in FEX's GL/Vulkan/ALSA thunk layer |
| SMC detection, MTrack | `nativizer --fex-debug=mtrack %command%` | mprotect-based self-modifying-code handling |
| SMC detection, mprotect | `nativizer --fex-debug=mprotect %command%` | MTrack-based SMC handling is the default |
| shared L2 code cache | `nativizer --fex-debug=nol2 %command%` | stale host blocks served across cores |
| on-disk host cache | `nativizer --fex-debug=nodisk %command%` | stale translations from an earlier run |
| disk-cache validation | `nativizer --fex-debug=validate %command%` | cache entries need validating before use |

The SMC/L2/disk-cache tests matter most for **JVMs**: HotSpot rewrites generated
code constantly (inline caches, nmethods), so FEX's invalidation path
(write-protect the guest page, discard the host translation, re-translate) is
exercised thousands of times per minute. See `docs/plans/eden-fex-crash.md` in the `armada-tools` repo for a
worked example where the faulting guest `rip` sits inside one of FEX's own SMC
intervals.

`--fex-test MODE` is the same thing (`--fex-debug` is implied). The exact env
sets are `FEX_MULTIBLOCK=0 FEX_O0=1`, `FEX_TSOENABLED=1
FEX_VECTORTSOENABLED=1 FEX_MEMCPYSETTSOENABLED=1`, and `FEX_THUNKCONFIG=""`.

Without nativizer the equivalent is `FEX_SILENTLOG=0
FEX_OUTPUTLOG=/tmp/fex-game.log PROTON_LOG=1 %command%`. For a Proton title,
also attach its log at `~/steam-<appid>.log`; native Linux launches simply
ignore `PROTON_LOG`. Attach the capture files and the output of `uname -rm`,
`getconf PAGESIZE`, `FEXGetConfig --version` and `vulkaninfo --summary`; note
whether the binary is 32- or 64-bit and which engine it uses.

FEX and game logs can contain account IDs, save paths and machine names. Check
them before posting publicly (`.clinerules/privacy-rules.md`).

## Developer environment variables

These are for testing and debugging. Leave them unset in normal use.

| Variable | Effect |
| --- | --- |
| `NATIVIZER_FORCE_SWAP=1` | On x86_64 (and as an override on ARM64): attempt a swap even when one would normally not happen. |
| `NATIVIZER_JAVA=<path>` | Use exactly this `bin/java` as the runtime. The architecture must match the host. |
| `NATIVIZER_NO_FALLBACK=1` | Do not re-exec the original command when the swap fails; exit instead so the failure is visible. |
| `NATIVIZER_STEAMWORKS_LIB=<dir>` | Copy the `.so` files from this directory into LWJGL's shared extraction directory before launch (Steamworks JNI shadowing experiment; takes precedence over `--steam-stub`). Best effort: a jar-aware loader may re-extract its own copy. On ARM64 the same directory is also staged into the LibGDX/LWJGL override dirs. |
| `NATIVIZER_PAYLOAD_DIR=<dir>` | Use this payload tree (`<name>/<version>/linux-<arch>`) instead of `~/.local/share/nativizer/payloads/`. |
| `NATIVIZER_LIBGDX_LIBS=<dir>` | Legacy override: stage this directory as the LibGDX bundle (alias `gdx64`). |
| `NATIVIZER_LWJGL_LIBS=<dir>` | Legacy override: stage this directory as the LWJGL bundle (`liblwjgl.so`, `libglfw.so`, `libopenal.so`, …) on `org.lwjgl.librarypath`. `bin/fetch-payloads.sh` fetches the versioned payloads. |
| `NATIVIZER_STEAM_STUB=1` | Same as `--steam-stub`: stage the fake Steamworks JNI for this architecture. |
| `NATIVIZER_STEAM_STUB_DIR=<dir>` | Explicit stub payload directory (contains `libsteamworks4j.so` + `libsteam_api.so`). |
| `NATIVIZER_FEX_DEBUG=1` | Same as `--fex-debug`: force observation and capture FEX logs/metadata. |
| `NATIVIZER_FEX_TEST=jit\|tso\|thunks` | Apply a FEX isolation override (implies `NATIVIZER_FEX_DEBUG=1`). |
| `NATIVIZER_FEX_DIR=<dir>` | Capture root (default `<state>/fex`). |
| `NATIVIZER_EXTRACT_DIR=<dir>` | Override the LWJGL extraction directory instead of `/tmp/lwjgl_<user>/<version>/<arch>`. |
| `NATIVIZER_LWJGL_VERSION=<v>` | Version component of the extraction directory (default `3.4.1+2`). |

### ARM64 runtimes

On an ARM64 host nativizer looks for a runtime in this order:

1. `NATIVIZER_JAVA` if set;
2. the first `<dir>/bin/java` under `~/.local/share/nativizer/runtimes/` whose
   `release` file reports `OS_ARCH=aarch64`;
3. the system `java` (or `JAVA_HOME`) as a fallback.

For the verified ARM64 target the directory should hold a Temurin
`17.0.21.1+2` aarch64 JRE; on a handheld with no system JVM,
`tools/remote/nativizer-target.sh provision-java` installs that pinned build
(SHA-256 checked) into this exact directory. If the runtime is missing or
reports the wrong architecture, nativizer falls back to Steam's original
command rather than risking the game.

A game whose depot only carries x86 LWJGL/LibGDX natives additionally needs the
matching payload staged: `bin/fetch-payloads.sh` downloads LWJGL 3.3.3/3.4.1 and
LibGDX 1.12.1 (arm64 + x64) plus the Matrix4 shadow, and
`bin/install-native-overrides.sh` publishes them into
`~/.local/share/nativizer/payloads/` (or point `NATIVIZER_PAYLOAD_DIR` at it).
Without a payload the swap falls back with `payload-missing:<name>` instead of
starting a game that cannot render.

### Steamworks on ARM64

Steamworks needs Valve's `libsteam_api.so` **and** the game's JNI wrapper.
`steamworks4j-build/build.sh` builds an ARM64 `libsteamworks4j.so` from a
pinned upstream checkout (cloned on demand into `artifacts/`) plus the extra
functions the depot's FAIR build calls
(see `doc/plans/steamworks4j.md`). Install the pair with
`bin/install-native-overrides.sh`; nativizer then finds it automatically for a
`steamworks4j=1.10.2-FAIR` fingerprint (`native-overrides/steamworks4j/1.10.2/
<arch>`), or use `NATIVIZER_STEAMWORKS_LIB=<dir>`. The pair is staged into the
LWJGL extraction directory and the staged override dir. Real Steam is required
(no offline mode); single-player, stats, achievements and Workshop work. Steam
P2P multiplayer is implemented from the Intel FAIR JNI's behavior and passes a
one-process loopback probe; a two-client play test is still pending.


## Testing the wrapper without Steam

The reproducer is the fast test bed:

```bash
# observation mode: prints facts, runs the sim untouched
nativizer run -- <depot>/jre/bin/java -cp '<sim>/lib/*' nativizer.sim.NecesseSim \
  --headless --no-audio --no-steam

# forced JVM swap on Intel
NATIVIZER_FORCE_SWAP=1 nativizer <depot>/jre/bin/java -cp '<sim>/lib/*' \
  nativizer.sim.NecesseSim --headless --no-audio --no-steam

# fallback and watchdog paths
NATIVIZER_FORCE_SWAP=1 nativizer <depot>/jre/bin/java -cp '<sim>/lib/*' \
  nativizer.sim.NecesseSim --headless --no-audio --steam-init-fail=exit
```

The real depot can be run through the wrapper on Intel too:

```bash
bin/run-necesse.sh --no-install --timeout 25 \
  --nativizer swapper/target/release/nativizer
```

If the game insists on Steamworks and you do not have the (real) ARM64 JNI yet,
the local stub can stand in — visually the game runs normally, minus every Steam
feature (see `steam-stub/README.md`):

```bash
just build-steam-stub                 # both arches -> swapper/native-overrides/steam-stub/
nativizer --steam-stub --measure ./jre/bin/java <depot flags> -jar Necesse.jar
```

For the second target, the generic harness discovers the Packr launch:

```bash
bin/run-steam-game.sh --appid 1279600 --status
bin/run-steam-game.sh --appid 1279600 --timeout 15 \
  --nativizer swapper/target/release/nativizer --measure --ignore-start 5
# forced mechanism proof on Intel (the demo's own Java 21):
NATIVIZER_FORCE_SWAP=1 \
NATIVIZER_JAVA="$HOME/.steam/steam/steamapps/common/Songs of Syx Demo/jre/bin/java" \
  bin/run-steam-game.sh --appid 1279600 --timeout 15 \
  --nativizer swapper/target/release/nativizer --measure --ignore-start 5
```

`just run-syx 30` / `just measure-syx 60 5` wrap the same commands.

Space Haven (LibGDX) uses the same harness:

```bash
just status-game 979110
bin/run-steam-game.sh --appid 979110 --timeout 15 \
  --nativizer swapper/target/release/nativizer --measure --ignore-start 5
# forced flow on Intel (host Java 17, x86 LibGDX natives):
NATIVIZER_FORCE_SWAP=1 bin/run-steam-game.sh --appid 979110 --timeout 20 \
  --nativizer swapper/target/release/nativizer --measure --ignore-start 5
```

`just run-spacehaven 30` / `just measure-spacehaven 60 5` wrap the same commands.
On ARM the swap stages the LibGDX payload and, because the bundled Steamworks4j
is `1.10.0` **x86-only**, the automatically built `1.10.0` ARM64 pair once
`just build-steamworks-spacehaven` has run (or point `NATIVIZER_STEAMWORKS_LIB`
at another pair).

Eden Crafters is the first **Windows-only** depot. Its launcher embeds a JVM, so
nativizer rebuilds the Java command and runs it in a staged working directory
(see above); you only name the launcher and let the profile do the rest:

```bash
just fetch-payloads             # LWJGL 3.3.3 + LibGDX 1.12.1 + Matrix4 shadow
just build-steamworks-osaris    # 1.9.0 + 17 networking natives (ARM64)
just run-eden 60                # or: just measure-eden 90 20

# equivalent, with any timeout/measurement flags:
bin/run-steam-game.sh --appid 2570210 --command './EdenCrafters.exe' \
  --timeout 60 --nativizer swapper/target/release/nativizer
```

The profile is verified, so it swaps without `NATIVIZER_FORCE_SWAP` on both
x86_64 and aarch64. Saves and settings stay in `~/.edencrafters` (Proton uses
`pfx/drive_c/users/steamuser/AppData/Roaming/.edencrafters`); the depot itself is
never written to.

## Privacy

The game's own logs (`~/.config/Necesse/latest-log.txt`) and the console copies
kept under `~/.local/state/nativizer/necesse-run/` contain your Steam account
identity. They are runtime artifacts: do not paste them into issues, docs or
commits. See `.clinerules/privacy-rules.md`.

## What this phase does not do yet

- No ARM64 performance claim yet: the Intel swap is the same architecture. ARM64
  performance (and a FEX-free launch) is measured in Phase 2; the Songs of Syx
  demo is the second verified profile.
- No save bridge yet: `-datadir` is passed through untouched.
- No Armada manifest integration or Steam proxy.
- ARM64 Steamworks still needs the rebuilt `libsteamworks4j.so` pair (Phase 2);
  `NATIVIZER_STEAMWORKS_LIB` only exercises the staging path. The Songs of Syx
  demo and Space Haven bundle Steamworks entries in their fat jars (x86 JNI in
  both); verify whether they initialize Steamworks on ARM before relying on the
  native swap.
- The LibGDX adapter is inspection-driven for Space Haven; other LibGDX games
  need a matching ARM64 LibGDX payload in `NATIVIZER_LIBGDX_LIBS` or the data
  cache until their profiles are verified.

