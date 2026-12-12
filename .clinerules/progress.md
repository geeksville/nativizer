# Progress

## Status Snapshot (2026-12-12)

| Area | Status |
| --- | --- |
| Design proposal | ✅ Written and committed (`doc/plans/idea.md`, `ede9bcd`) |
| Memory bank | ✅ Committed (`04d80f1 add bank`); `environment-rules.md` added, edits uncommitted |
| Phase 0 recon tooling (`probes/inspect-necesse.sh`) | ❌ Not started |
| Target Spec (pinned dependency matrix) | ❌ Not captured |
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

## What's Left to Build (roadmap checklist)

### Phase 0 — Target reconnaissance (Days 1–2)
- [ ] `probes/inspect-necesse.sh`: depot type, launcher script/JVM flags, JRE version, LWJGL patch/module list, `steamworks4j` version, JNI symbols, native-loading pattern, behavior when `SteamAPI.init()` fails.
- [ ] Record findings as a Target Spec doc; pin all dependency versions.

### Phase 1 — Build & validate `necesse-probe` (Days 3–7)
- [ ] Install/pin JDK 17 **in the `ubuntu-dev2` distrobox** + commit a Gradle wrapper; scaffold `probes/necesse-probe/`.
- [ ] Implement `Probe.java`: LWJGL load path, GLFW fullscreen GL render + `GL_RENDERER`/`GL_VERSION` logging, gamepad polling, OpenAL tone, `SteamAPI.loadLibraries()/init()` + SteamID/AppBuildId readout, on-screen PASS/FALLBACK.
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
| No ARM64 `libsteam_api.so` from Valve; `steamworks4j` JNI must be rebuilt for aarch64 | Blocks Steam features; possibly blocks startup if the game requires init | Prove in probe; v0.1 local stub for offline/LAN; v0.2 out-of-process x86 proxy. |
| Save-tree divergence (Proton vs. native paths) | Data loss / split worlds | Backup-before-reconcile save bridge; single canonical tree for both launch paths. |
| Gamescope direct scanout breakage | Stutter/extra copy, poor battery | Strip x86 `LD_PRELOAD`, no nested gamescope, MangoHud hidden, pin GLFW backend (Wayland vs. XWayland) empirically. |
| Freedreno vs. Zink/Turnip differences on Adreno 740/830 (e.g. UBWC modifiers) | Rendering/scanout glitches | Probe A/B matrix incl. `TU_DEBUG=noubwc`. |
| FEX software TSO overhead | Perf claims hard to quantify | Benchmark CPU-heavy late-game scenario, not just menus. |
| Version drift after game updates | Silent breakage | Strict `(appid, lwjgl, steamworks4j)` match → automatic fallback; fingerprint must stay <20 ms. |
| Host is x86_64 without ARM64 toolchain/JDK | Cannot build/test natively | Containerized aarch64 builds + `qemu-aarch64` smoke tests + on-device validation. |
| Probe requires copyrighted game assets | CI cannot use real depot | `mock-depot/` fixture with x86_64 JRE. |

## Evolution of Decisions

- 2026-12-12 — Proposal revised (per the idea doc) from "debate against the full game" to **probe-first**: a `necesse-probe` reproducer becomes the primary dev sandbox and regression suite.
- 2026-12-12 — Old "Section 7 recon" promoted to **Phase 0** so reconnaissance drives all downstream version pinning.
- 2026-12-12 — Roadmap renumbered Phase 0–5 with the Steamworks IPC proxy split into v0.1 stub then v0.2 proxy.
- 2026-12-12 — Memory bank established; implementation language choice (Rust vs. Go) and product naming (`nativizer` vs. `armada-native-swap`) left open.
- 2026-12-12 — **Host installs forbidden** (Bazzite rpm-ostree). All deb/apt needs (JDK 17, clang, `aarch64-linux-gnu-gcc`) run inside the `ubuntu-dev2` distrobox via `distrobox enter ubuntu-dev2 -- ...`; a devcontainer supersedes this later (`environment-rules.md`).
- 2026-12-12 — `.clinerules/` committed as `04d80f1 add bank`.

## Immediate Next Actions

1. Commit the `.clinerules/` update (new `environment-rules.md` + references).
2. Draft and run `probes/inspect-necesse.sh` against a real Steam Necesse install; write the Target Spec.
3. Install/pin JDK 17 (inside `ubuntu-dev2`) + Gradle wrapper for Phase 1 scaffolding.
