# Progress

## Status Snapshot (2026-12-12)

| Area | Status |
| --- | --- |
| Design proposal | ✅ Written (`doc/plans/idea.md`, `ede9bcd`); revised post-recon with verified pins + feasibility assessment |
| Memory bank | ✅ Committed (`04d80f1 add bank`); `environment-rules.md` added, edits uncommitted |
| Phase 0 recon tooling (`probes/inspect-necesse.sh`) | ✅ Written, validated against the local install |
| Target Spec (pinned dependency matrix) | ✅ `doc/plans/target-spec-necesse.md` + raw artifacts in `doc/plans/recon/` |
| `probes/necesse-probe` app | ❌ Not started |
| `swapper/` launcher (fingerprinter/resolver/watchdog) | ❌ Not started |
| `steam-proxy/` (x86 IPC + ARM64 Steam shim) | ❌ Not started |
| Manifests (`manifests/`, Armada `native-swap.json`) | ❌ Not started |
| CI / automated tests | ❌ Not started |
| Armada OS integration | ❌ Not started |

## What Works Today

- A concrete, de-risked plan exists that mirrors Necesse's stack in a testable reproducer and sequences work Phase 0 → 5.
- Documentation/continuity structure in place (`doc/plans/` + committed `.clinerules/` memory bank).
- Environment rule established: `ubuntu-dev2` distrobox is the only place for deb/apt installs and Linux dev toolchains; the Bazzite host stays pristine (no rpm/deb installs).
- Host toolchain supports immediate Rust work and containerized ARM64 cross-builds; `qemu-aarch64` is available for cheap smoke tests.
- Phase 0 facts are pinned: Linux depot 1169045 / build 27112537, game 1.4.0, Temurin 17.0.21.1+2, LWJGL 3.4.1+2 (core/glfw/opengl/openal/stb), `steamworks4j-1.10.2-FAIR` (369 JNI symbols), exact JVM flags, launch/env contract, native extraction path, and the Steam-init failure path.
- JDK 17 (17.0.21.1) is installed inside `ubuntu-dev2` (`javac`/`javap`); host remains untouched.

## What's Left to Build (roadmap checklist)

### Phase 0 — Target reconnaissance (Days 1–2) — ✅ DONE 2026-12-12
- [x] `probes/inspect-necesse.sh`: depot type (Linux 1169045, no Proton prefix), exact launch flags, JRE 17.0.21.1+2, LWJGL 3.4.1+2 modules, `steamworks4j-1.10.2-FAIR`, 369 JNI symbols, `/tmp/lwjgl_*` native extraction, `SteamAPI.init()` failure behaviour.
- [x] Recorded as `doc/plans/target-spec-necesse.md` with raw hashes/symbols/ELF metadata in `doc/plans/recon/`.
- [ ] Re-confirm depot selection + FEX/Gamescope specifics on Odin 3 / Retroid Pocket 6.

### Phase 1 — Build & validate `necesse-probe` (Days 3–7)
- [x] JDK 17 installed **in the `ubuntu-dev2` distrobox** (17.0.21.1, `javac`/`javap`).
- [ ] Commit a Gradle **wrapper** (apt Gradle too old); scaffold `probes/necesse-probe/` pinned to the Target Spec.
- [ ] Implement `Probe.java`: LWJGL load path, GLFW fullscreen GL render + `GL_RENDERER`/`GL_VERSION` logging, gamepad polling, OpenAL tone, `SteamAPI.loadLibraries(loader)` / `restartAppIfNecessary(1169040)` / `initEx()` / `init()` + SteamUser/SteamApps/SteamUserStats/SteamUGC readout, on-screen PASS/FALLBACK.
- [ ] Fault flags `--crash-early`, `--bad-jni`.
- [ ] `mock-depot/` with x86_64 JRE for wrapper/fingerprint tests.
- [ ] Baseline run under FEX-Emu; then native ARM64 run.
- [ ] Validate on Odin 3 / Retroid Pocket 6: rendering, `drm_info` direct scanout, gamepad, audio, Steamworks init; A/B Freedreno vs. Zink.

### Phase 2 — Manual native run of real Necesse (Week 2)
- [ ] Minimal shell harness applying probe-proven runtime + env to untouched `Necesse.jar`.
- [ ] Verify menus, world load, controller, audio, save continuity.
- [ ] FEX vs. native benchmarks: cold launch, late-game 25+ settler CPU stress, 60 FPS wattage soak, `perf` flamegraphs, `mangoapp` frametimes.

### Phase 3 — Production `armada-native-swap` + watchdog (Weeks 3–4)
- [ ] Fingerprinter, runtime cache resolver, save bridge, `LD_PRELOAD` sanitizer, 10 s watchdog with automatic FEX fallback.
- [ ] Probe-driven test suite (`--crash-early`, `--bad-jni`) wired into CI.
- [ ] Steam launch-option and `/usr/libexec/armada/armada-game-launch` integration.

### Phase 4 — Steamworks IPC bridge & Armada integration (Weeks 5–6)
- [ ] `steam-api-proxy-x86_64` + ARM64 `libsteam_api.so` shim over Unix socket; validate SteamID, achievements, lobbies via probe first.
- [ ] Align manifest format with `/etc/armada/game-tweaks.json`; ship verified profiles.

### Phase 5 — Generalization (Week 7+)
- [ ] Java/LWJGL: Slay the Spire, Project Zomboid, Songs of Syx, Starsector.
- [ ] LÖVE2D: Balatro.
- [ ] .NET/FNA/MonoGame: Stardew Valley, Celeste, Terraria.
- [ ] Unity 6 Mono: Core Keeper, Hollow Knight: Silksong (OverlayFS swap of Windows ARM64 `UnityPlayer.dll` + `mono-2.0-bdwgc.dll`).

## Known Issues & Risks

| Risk | Impact | Mitigation / plan |
| --- | --- | --- |
| No ARM64 `libsteam_api.so` from Valve; `steamworks4j` JNI must be rebuilt for aarch64 | **Blocks startup** — the game has no offline mode | v0.1 stub must make `SteamAPI.init()` true and keep stats/UGC/input objects alive; v0.2 out-of-process x86 proxy. |
| `steamworks4j-1.10.2-FAIR` is a custom build; patches unknown | ARM64 JNI may miss Fair-specific symbols | Rebuild from 1.10.2 source; diff exported `Java_*` symbols against `doc/plans/recon/steamworks4j-1.10.2-FAIR.x86_64.jni-symbols.txt`. |
| Failed `SteamAPI.init()` hangs on a Swing `NoticeJFrame` + dispose NPE | Wrapper must not wait for process exit | Watchdog must detect early failure (<1 s) and fall back without waiting; avoid orphan dialogs. |
| Save-tree divergence (Proton vs. native paths) | Data loss / split worlds | Backup-before-reconcile save bridge; single canonical tree for both launch paths. |
| Gamescope direct scanout breakage; depot GLFW is X11-only | Stutter/extra copy, poor battery | Strip x86 `LD_PRELOAD`, no nested gamescope, MangoHud hidden, use XWayland for v0.1, measure `drm_info`; Wayland GLFW build only if needed. |
| Freedreno vs. Zink/Turnip differences on Adreno 740/830 (e.g. UBWC modifiers) | Rendering/scanout glitches | Probe A/B matrix incl. `TU_DEBUG=noubwc`. |
| Mesa/gallium instability (depot contains `hs_err_pid6777.log`: SIGSEGV in `libgallium-25.2.4.so` after 14 min) | Random crashes mid-game | Long soak tests, Freedreno/Zink A/B, driver pinning on Armada OS. |
| FEX software TSO overhead | Perf claims hard to quantify | Benchmark CPU-heavy late-game scenario, not just menus. |
| Version drift after game updates | Silent breakage | Strict match on `(appid, buildid, lwjgl version, steamworks4j version)` → automatic fallback; fingerprint must stay <20 ms. |
| Host is x86_64 without an ARM64 JNI toolchain | Cannot build/test natively | JDK now in `ubuntu-dev2`; add `aarch64-linux-gnu-gcc`/clang, containerized builds + `qemu-aarch64` smoke tests + on-device validation. |
| Probe requires copyrighted game assets | CI cannot use real depot | `mock-depot/` fixture with x86_64 JRE. |

## Evolution of Decisions

- 2026-12-12 — Proposal revised (per the idea doc) from "debate against the full game" to **probe-first**: a `necesse-probe` reproducer becomes the primary dev sandbox and regression suite.
- 2026-12-12 — Old "Section 7 recon" promoted to **Phase 0** so reconnaissance drives all downstream version pinning.
- 2026-12-12 — Roadmap renumbered Phase 0–5 with the Steamworks IPC proxy split into v0.1 stub then v0.2 proxy.
- 2026-12-12 — Memory bank established; implementation language choice (Rust vs. Go) and product naming (`nativizer` vs. `armada-native-swap`) left open.
- 2026-12-12 — **Host installs forbidden** (Bazzite rpm-ostree). All deb/apt needs (JDK 17, clang, `aarch64-linux-gnu-gcc`) run inside the `ubuntu-dev2` distrobox via `distrobox enter ubuntu-dev2 -- ...`; a devcontainer supersedes this later (`environment-rules.md`).
- 2026-12-12 — `.clinerules/` committed as `04d80f1 add bank`.
- 2026-12-12 — **Phase 0 completed.** Verified AppID 1169040, Linux depot 1169045, build 27112537; actual stack is Temurin 17.0.21.1+2 + LWJGL **3.4.1+2** + custom **steamworks4j 1.10.2-FAIR** (superseding the proposal's 3.3.x / stock steamworks4j assumption).
- 2026-12-12 — **Steamworks is mandatory at startup** (no `--nosteam`/offline); v0.1 plan changed from "offline/LAN stub" to "stub that makes init succeed and survives startup API calls".
- 2026-12-12 — JDK 17 installed in `ubuntu-dev2`; Gradle wrapper still to be added for the probe.
- 2026-12-12 — `doc/plans/idea.md` reconciled with Phase 0: pinned stack, no-offline Steamworks requirement, `-datadir`/native-loader corrections, updated probe/watchdog design, and a post-recon feasibility verdict with kill/continue criteria.

## Immediate Next Actions

1. Review/commit Phase 0 artifacts (`probes/inspect-necesse.sh`, `doc/plans/target-spec-necesse.md`, `doc/plans/recon/`, memory-bank updates).
2. Add a Gradle wrapper and scaffold `probes/necesse-probe/` pinned to the Target Spec.
3. Build the aarch64 `libsteamworks4j.so` + stub `libsteam_api.so`; diff JNI exports against the recon symbol list.
4. Re-check depot selection and FEX/Gamescope/scanout on Odin 3 / Retroid Pocket 6.
