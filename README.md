# nativizer

A lot of games on ARM64 gaming handhelds run through FEX-Emu, which translates
x86 code to ARM while you play. That works, but for games written in Java (or C#) we can possibly avoid that extra JIT. The game itself is just bytecode. 
The only pieces that actually need translating are the VM and the native libraries 
hanging off it, and those can be swapped for ARM64 builds.

So that's what this does. nativizer runs the game on a native runtime with
native graphics, audio and Steamworks libraries, and leaves everything else
alone. Nothing inside your Steam library changes: no patched jars, no extra
files in the game folder, and "verify integrity of game files" stays a no-op.

If the swap doesn't look right (unknown game version, a library that won't
load, a crash in the first few seconds), the launcher quietly runs the game the
old way instead. Ideally you never notice either path. The difference shows up
in frame times and battery drain, not in dialogs.

## Related: armada-tools

The general ARM64/Armada tooling that grew out of this project — device operations
(backup, SD-card automount), perf capture, translator/Machlator/Mesa build and
debug tooling, benchmark suites, research docs and reusable AI skills — now lives
in its own repository, **`armada-tools`** (GPL-3.0). That repo also holds the
standalone probe experiments (`tools/probes/`: `fex-cpu-probe`, `NetworkingProbe`,
`SteamInitProbe`, the generic Steam-install recon script `inspect-steam-game.sh`). The former submodules
(`armada`, `armor`, `machlator`, `vela`) are cloned there with `install.py` into
`projects/`; this repo keeps the runtime-swap project: `swapper/`, `probes/`,
`steam-stub/`, `steamworks4j-build/`, `bin/` and `doc/` here.

## Status

Early days, but the reproducer is real now. `probes/necesse-sim` is a small
Java + LWJGL + Steamworks app that mirrors Necesse's runtime stack, builds with
a pinned Gradle wrapper, and was validated on Intel against the actual game
libraries (including a real `SteamAPI.init()`). The devcontainer carries the
toolchain and `bin/install-steam.sh` installs Steam on demand (the client needs
an interactive login, so it is not baked into the image). `tools/remote/nativizer-target.sh` deploys and runs the sim on an ARM64 target over SSH
(over the generic `armada-tools` SSH harness) and collects the logs. `swapper/`
is the launcher: fingerprinter, runtime swap, watchdog/fallback and measurement.
The launcher is **profile/inspection driven**, not Necesse-specific: it reads the
Steam appmanifest, the game's JRE, its jars/Packr `config.json`, and decides from
those facts. Verified profiles today are Necesse, the **Songs of Syx demo** and
**Space Haven**; unknown Java games are fingerprinted and measured but stay
inspect-only on ARM until a profile pins them. `bin/run-necesse.sh` /
`bin/run-steam-game.sh` run real depots inside the container, so the Intel
baseline is reproducible.

The first ARM64 device is now wired in: a **Steam Frame** (SteamOS, Snapdragon
SM8650, Adreno 750). `just target-check` / `target-java` / `target-sim` /
`target-launcher` / `target-game` drive it over SSH. On the Frame the launcher
runs natively, fingerprints the installed depot (`decision=swap`), the reproducer
passes headless and on-screen (zink/Turnip, OpenAL), and the measurement report
has real ARM data: gamescope's own FPS, the hottest of 19 CPU thermal sensors,
GPU clock from devfreq, and SoC power summed from the PMIC rails. The ARM64
Steamworks gap is closed: `steamworks4j-build/` builds a real
`libsteamworks4j.so` from a pinned upstream checkout (shallow-cloned into the
git-ignored `artifacts/` on demand) plus the functions the
depot's FAIR build calls, paired with Valve's SDK 1.64 `linuxarm64` shim. On the
Frame the unmodified game now authenticates through the ARM64 Steam client,
loads its Workshop mods and runs natively; the Steam P2P networking surface is
implemented from the Intel FAIR JNI's behavior (two-client play test pending).
See `doc/plans/steamworks4j.md`.

## Targets

- **Necesse** (appid `1169040`) on Armada OS, on an AYN Odin 3 or Retroid
  Pocket 6.
- **Songs of Syx demo** (appid `1279600`) as the second LWJGL target: a fat jar
  with bundled Java 21 and per-platform (including arm64) LWJGL natives,
  launched by a Packr `songsofsyx` binary + `config.json`.
- **Space Haven** (appid `979110`) as the LibGDX target: a fat jar with
  LibGDX 1.12.1 + LWJGL 3.3.6 Linux ARM64 natives, launched by a Packr
  `spacehaven` binary. The game hardcodes `gdx64` names, so nativizer stages
  the bundled ARM64 LibGDX payload under those aliases.
- Other engines (LÖVE, .NET/FNA, Unity Mono) come later, if the pattern holds up
  on something real.

## Layout

```text
.devcontainer/             dev container: JDK 17, Rust, aarch64 cross toolchain, qemu
bin/                       helper scripts: install-steam.sh, run-necesse.sh,
                           run-steam-game.sh (generic app-id harness)
probes/necesse-sim/        the reproducer: Java + LWJGL 3.4.1 + steamworks4j
tools/remote/                nativizer device flows (sim/launcher/depot) on top of the
                           armada-tools SSH harness (`tools/device/target/target.sh`)
swapper/                   the launcher itself (Rust; profiles, swap, watchdog, measurement)
swapper/native-overrides/  ARM64 LibGDX payloads staged for Space Haven
steam-proxy/               fallback bridge for x86-only Steam clients (maybe never needed)
manifests/                 per-game compatibility profiles
doc/plans/                 design doc, target spec, recon notes, measurement plan, build & test guide
doc/user-guide.md          install, Steam launch option, profiles, logs, measurements, flags
doc/benchmarks.md          native-vs-FEX results, grouped by game and device
```

## Trying the launcher

The launcher is `swapper/target/release/nativizer`. The intended use is a Steam
launch option:

```text
nativizer %command%
```

On Intel it fingerprints the game, prints what it found and runs Steam's command
untouched. To exercise the swap itself on an Intel machine:

```text
NATIVIZER_FORCE_SWAP=1 nativizer %command%
```

That replaces the depot's JRE with the system JVM and supervises the game. On
ARM64 the same binary performs the real swap. Full instructions, log locations,
fallback reasons and developer variables: `doc/user-guide.md`.

If the suspicion is a **FEX-Emu bug** rather than a swap failure, add
`--fex-debug` (`--fex-debug=jit|tso|thunks` for the isolation tests): it keeps
the original FEX path and writes FEX's own log, the game output and the machine
metadata a FEX maintainer asks for under `~/.local/state/nativizer/fex/`
(including Proton's log, Armada's per-launch FEX config and any `hs_err` file).

On ARM64 SteamOS the x86 emulator is **inside** Proton (wow64/arm64ec
`libarm64ecfex`), and that FEX ignores `FEX_*` environment variables and the
on-disk `share/fex-emu/Config.json`; it only reads `FEX_APP_CONFIG`. nativizer
therefore merges `SilentLog`/`OutputLog` and the isolation keys into that file
when a launcher provides one (and restores it afterwards). `FEX_OUTPUTLOG`
alone is a no-op there — pass the launcher itself as the `%command%`, not a
wrapper in front of it. Redact with `tools/redact-fex-capture.py` before
publishing a capture.

## More than one game

`nativizer` is inspection-driven: it identifies the game from `SteamAppId` (or
`--appid`), reads the depot's JRE/jars/Packr config, and matches a verified
profile. The same binary handles a direct `java -jar` launch (Necesse) and a
native Packr launcher (`songsofsyx`, reconstructed from `config.json`).

```bash
just games                              # list verified profiles
just status-game 1279600                # app manifest + discovered launch command
just install-game 1279600               # install through Steam
just run-game 1279600 30                # run through nativizer
just measure-game 1279600 60 5          # measured run (60 s, 5 s warm-up)
just run-syx 30                         # Songs of Syx Demo shortcut
just measure-syx 60 5                   # its measured run
just run-spacehaven 30                  # Space Haven shortcut
just measure-spacehaven 60 5            # its measured run
```

`nativizer fingerprint --appid 1279600` prints `profile`, `launcher`, `main_jar`,
`main_class`, `lwjgl_bundled`, `libgdx`, `libgdx_arm64_bundled`, `match` and
`decision`. Unknown Java games are
fingerprinted/measured, but are **inspect-only on aarch64** until a verified
profile pins their runtime contract (`NATIVIZER_FORCE_SWAP=1` is the developer
escape hatch), so a game update cannot silently produce a broken swap.

## Measuring a run

Every launch nativizer supervises is measured by default: per-second CPU, RAM
(RSS/PSS and share of physical memory), temperatures, power/energy and FPS
where MangoHud or a frame marker is available. On exit it prints a short report
and writes `~/.local/state/nativizer/measure/last.csv` plus
`last-report.txt`/`.json`:

```bash
just measure-sim 5 30     # windowed sim, marker FPS
just measure-intel 90     # real depot, observation mode (needs Steam)
just measure-swapped 90   # real depot, forced host-JVM swap
nativizer report --json   # re-print the last report
```

`--json` emits the report on stdout, `--ignore-start SECS` skips the warm-up,
and `--fps=off` gives an untouched baseline. Full details:
`doc/plans/measure.md` and `doc/user-guide.md`.

A/B results (native ARM64 vs. the legacy FEX path) live in `doc/benchmarks.md`.
The run/validate/record procedure and `just compare-reports legacy.json
native.json` are described in the `armada-tools` repository
(`.clinerules/skills/benchmarking/SKILL.md`); the headless Class B/C results and
the rest of the general ARM64/Armada tooling live there too.

## Building and testing

The `.devcontainer/` image carries the whole toolchain (Temurin 17, Rust 1.96,
the aarch64 cross compiler, qemu, `just` and the SSH harness tools). Open the
repo in the container and run:

```bash
just test          # PII guard, fmt/clippy/unit tests, sim build + headless run
just --list        # all recipes
```

Without the wrapper:

```bash
./probes/necesse-sim/gradlew -p probes/necesse-sim installDist
(cd swapper && cargo test)
tools/remote/nativizer-target.sh check
```

Without a devcontainer, nothing works by design — the Bazzite host never gets
packages, and the old `ubuntu-dev2` distrobox is retired. `TARGET_LOCAL=1` runs
the target harness in this same container, so the deploy/run/collect loop can
be exercised without the Odin 3:

```bash
TARGET_LOCAL=1 tools/remote/nativizer-target.sh deploy-run -- --headless --no-steam
```

Steam is not baked into the image (it needs an interactive login and ~700 MB of
files). To run the real Steamworks path on Intel, install it on demand and log
in once:

```bash
install-steam.sh     # bin/ is on PATH; idempotent
steam                # first run downloads the client
```

Once the client is running and logged in, `run-necesse.sh` installs the real
depot on demand and launches it with the depot's own JVM — the Intel baseline
the ARM64 swap has to match:

```bash
run-necesse.sh --status       # is the depot there, is Steam up, which buildid
run-necesse.sh --timeout 90   # install if needed, launch the unmodified game
```

The same two runs through the launcher are one recipe each (Steam still needs
to be running):

```bash
just run-n-intel              # observation: fingerprint, then Steam's command
just run-n-swapped            # forced host-JVM swap on Intel
```

`doc/plans/build-and-test.md` has the full guide: cross-compiling for
`aarch64-unknown-linux-gnu`, the qemu smoke test, and deploying/running on the
Odin 3.

## Notes

Everything targets Armada OS, which ships an ARM64 Steam client. Games still
fall back to FEX/Proton for anything nativizer doesn't cover. Build notes,
environment quirks and on-device test plans live in `doc/plans/`.

## License

GPL-3.0. See [LICENSE](LICENSE).
