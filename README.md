# nativizer

A lot of games on ARM64 gaming handhelds run through FEX-Emu, which translates
x86 code to ARM while you play. That works, but for games written in Java (or
Lua, or C#) we can possibly avoid that overheat. The game itself is just bytecode. 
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

## Status

Early days, but the reproducer is real now. `probes/necesse-sim` is a small
Java + LWJGL + Steamworks app that mirrors Necesse's runtime stack, builds with
a pinned Gradle wrapper, and was validated on Intel against the actual game
libraries (including a real `SteamAPI.init()`). The devcontainer carries the
toolchain and `bin/install-steam.sh` installs Steam on demand (the client needs
an interactive login, so it is not baked into the image). `tools/odin` deploys
and runs the sim on an ARM64 target over SSH and collects the logs. `swapper/`
is the launcher: fingerprinter, runtime swap, watchdog/fallback and measurement.
`bin/run-necesse.sh` installs the actual game on demand and runs the unmodified
depot inside the container, so the Intel baseline is reproducible too.

## First target

Necesse (Steam app 1169040) on Armada OS, on an AYN Odin 3 or Retroid Pocket 6.
Other engines (LÖVE, .NET/FNA, Unity Mono) come later, if the pattern holds up
on something real.

## Layout

```text
.devcontainer/             dev container: JDK 17, Rust, aarch64 cross toolchain, qemu
bin/                       helper scripts (install-steam.sh, run-necesse.sh)
probes/inspect-necesse.sh  read-only Phase 0 recon script
probes/necesse-sim/        the reproducer: Java + LWJGL 3.4.1 + steamworks4j
tools/odin/                deploy/run/collect harness for the ARM64 target
swapper/                   the launcher itself (Rust; fingerprinter + Phase 1.5 runtime swap)
steam-proxy/               fallback bridge for x86-only Steam clients (maybe never needed)
manifests/                 per-game compatibility profiles
doc/plans/                 design doc, target spec, recon notes, measurement plan, build & test guide
doc/user-guide.md          install, Steam launch option, logs, measurements, developer flags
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
tools/odin/odin.sh check
```

Without a devcontainer, nothing works by design — the Bazzite host never gets
packages, and the old `ubuntu-dev2` distrobox is retired. `ODIN_LOCAL=1` runs
the target harness in this same container, so the deploy/run/collect loop can
be exercised without the Odin 3:

```bash
ODIN_LOCAL=1 tools/odin/odin.sh deploy-run -- --headless --no-steam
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
