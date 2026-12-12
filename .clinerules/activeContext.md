# Active Context

## Current Focus (as of 2026-12-12)

**Repo bootstrap.** The repository contains only `doc/plans/idea.md` (the "Revised Project Proposal", commit `ede9bcd initial plan`). Memory bank initialized this session (`.clinerules/*.md`, still untracked in git). No source code, build system, tests, or CI exist yet.

The proposal's own sequencing says the *next* real work is **Phase 0: Target Reconnaissance against a real Necesse install** — no code should be written for the swapper before that target spec is captured.

## Recent Changes

- 2026-12-12: `ede9bcd initial plan` committed `doc/plans/idea.md` (178 lines) by Kevin Hester.
- 2026-12-12: `04d80f1 add bank` committed the initial memory bank.
- 2026-12-12: Added `.clinerules/environment-rules.md` — **host package installs are forbidden**; all deb/apt toolchain work (JDK, clang, aarch64 cross-gcc) goes through the `ubuntu-dev2` distrobox until a devcontainer exists. Cross-referenced from `techContext.md`, `activeContext.md`, `progress.md`. These edits are **uncommitted**.

## Next Steps (ordered)

1. Commit the `.clinerules/` update (new `environment-rules.md` + references).
2. Write `probes/inspect-necesse.sh` (Phase 0): detect depot type (Linux x86_64 vs Windows/Proton), locate main jar, read `META-INF/MANIFEST.MF`, capture launcher script + JVM flags (`-Xmx`, GC flags, main class, `--datadir`/`--nosteam` support), bundled JRE version, exact LWJGL patch/module list, exact `steamworks4j` version, JNI symbols (`nm -D`/`objdump -T`), and native loading pattern (jar extraction to `/tmp` vs. unpacked `lib/`).
3. Record results as a **Target Spec** document (suggested: `doc/plans/target-spec-necesse.md`) — this pins every dependency for the probe.
4. Scaffold `probes/necesse-probe/` (Gradle, `Probe.java`, `mock-depot/`) with versions from the Target Spec; run it under FEX-Emu first for a baseline, then natively.
5. Only after the probe passes: draft the `swapper/` crate skeleton.

## Active Decisions & Open Questions

| Topic | Status / notes |
| --- | --- |
| Implementation language: Rust vs. Go | **Leaning Rust** — proposal allows either; host already has Rust 1.96 with `cargo`/`clippy`/`rustfmt`, Go is not installed. Not formally decided. |
| Product/binary naming | Proposal uses `armada-native-swap`; repo dir is `nativizer`. Need one canonical name before code lands (affects paths like `~/.config/armada-native-swap/`, log locations, manifest names). |
| Probe build tooling | Proposal specifies Gradle (`build.gradle`). Host has **no JDK, no Gradle** and host installs are forbidden — install JDK 17 inside the `ubuntu-dev2` distrobox; commit a Gradle wrapper (apt Gradle 4.4.1 is too old). |
| ARM64 cross-compilation strategy | Host is x86_64; only `x86_64-unknown-linux-gnu` rust target installed, no `aarch64-linux-gnu-gcc`, no zig. Options: rustup target + cross linker (container/distrobox), or `cross`, or build on-device. Needs a decision before `swapper/` code. |
| Rust linking model (glibc vs. musl static) | Proposal wants a "single static ARM64 binary"; musl avoids glibc version coupling on Armada OS. Unvalidated. |
| Steamworks scope for v0.1 | Start with the stub/offline path (single-player + LAN) and defer the x86 IPC proxy to v0.2, exactly as proposed. |
| Manifest schema | Must align with `/etc/armada/game-tweaks.json`; schema not yet drafted. |
| Where the probe test matrix runs | On-device Game Mode is required for scanout/Steamworks truth; CI can only cover fingerprinter/fallback with `mock-depot/`. |

## Important Patterns & Preferences

- **Plans live in `doc/plans/`**; memory bank lives in `.clinerules/`. Keep design docs and agent memory separate but cross-referenced.
- **Reproducer-first**: every risky subsystem (JNI, scanout, input, audio, saves, watchdog) must be proven in `necesse-probe` before touching real Necesse.
- **Non-destructive by construction**: no writes into `steamapps/common/*`; runtime artifacts go to `~/.local/share/armada-native-swap/runtimes/`, state/logs to `~/.local/state/armada-native-swap/`, user config to `~/.config/armada-native-swap/`.
- **Fallback is a feature**, not an error path — it must be deterministic, fast, and logged.
- **Never install packages on the host** (Bazzite 45/rpm-ostree; no rpm/deb installs). Any deb/apt need (JDK, clang, aarch64 cross toolchain) goes through `distrobox enter ubuntu-dev2 -- ...`; full rule in `environment-rules.md`. A devcontainer will take over later.
- **Version pinning everywhere** (JDK, LWJGL, steamworks4j) — no "latest" resolution.
- Single `main` branch; commit messages are short lowercase summaries (e.g. `initial plan`).

## Learnings / Insights

- The biggest single risk is the ARM64 `libsteamworks4j.so` / `libsteam_api.so` gap; isolate it first in the probe.
- FEX's software TSO is the main *performance* motivator (10%–35%+ CPU-bound), which argues for benchmarking CPU-heavy late-game saves, not just menus.
- Gamescope direct scanout is fragile to environment pollution — stripping x86 `LD_PRELOAD` entries and avoiding nested gamescope are hard requirements, not optimizations.
- Save-path continuity between Proton and native Linux is a data-loss risk that deserves the backup-before-reconcile rule.
