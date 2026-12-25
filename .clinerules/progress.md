# Progress

## Status Snapshot (2026-12-12)

| Area | Status |
| --- | --- |
| Design proposal | ✅ Written (`doc/plans/idea.md`, `ede9bcd`); revised post-recon with verified pins + feasibility assessment |
| Memory bank | ✅ Committed (`04d80f1 add bank`); `environment-rules.md` added, edits uncommitted |
| Repo root docs | ✅ `README.md` + GPL-3.0 `LICENSE` |
| Devcontainer (`.devcontainer/`) | ✅ The dev environment (JDK 17, Rust + aarch64 cross, qemu, harness tools); distrobox retired |
| Steam on Intel (devcontainer) | ✅ On-demand `bin/install-steam.sh`; client installed and reached the login window |
| Real Necesse on Intel (devcontainer) | ✅ `bin/run-necesse.sh` installs appid 1169040 on demand and launches the unmodified depot: GL 4.6, LWJGL 3.4.1+2, Steamworks auth, 2 Workshop mods, 90 s soak `verdict=PASS` |
| Phase 0 recon tooling (`probes/inspect-necesse.sh`) | ✅ Written, validated against the local install |
| Target Spec (pinned dependency matrix) | ✅ `doc/plans/target-spec-necesse.md` + raw artifacts in `doc/plans/recon/` |
| Steamworks ARM64 recon | ✅ `doc/plans/steamworks-arm64-recon.md` + `doc/plans/recon/steamworks-sdk-linuxarm64.txt` |
| `probes/necesse-sim` app | ✅ Built, runs on Intel (GL/OpenAL/gamepad/Steamworks); ARM64 needs the rebuilt JNI |
| `tools/target` target harness | ✅ Drives the Steam Frame over ssh (facts, provision-java, sim, launcher, game-run) and `TARGET_LOCAL=1` in the container |
| First ARM64 device (Steam Frame) | ✅ `nativizer` runs natively, fingerprints the real depot, sim passes headless + windowed (zink/Turnip), ARM measurement works |
| ARM64 Steamworks JNI | ✅ **Built** (`steamworks4j-build/`, 369/369 exports, SDK 1.64 pair); real Steam init/Workshop validated on the Frame. SteamNetworkingMessages implemented from the Intel build's behavior; loopback probe passes (two-client play test pending). |
| `swapper/` launcher (fingerprinter/resolver/watchdog) | 🟢 Fingerprinter + Phase 1.5 launcher + Phase 1.6 measurement done; save bridge/manifest still pending |
| Measurement & reporting (Phase 1.6) | ✅ `/proc`//`/sys` sampler, MangoHud/marker FPS, RAM RSS/PSS/%, text/JSON/CSV reports, `nativizer report`, `just measure-*` recipes; validated on the real depot and under qemu |
| Benchmarking (skill + `doc/benchmarks.md`) | 🟢 Procedure/scripts (`compare.py`, `fetch-report.sh`, `just compare-reports`) and the game→device results doc are in place; the first native-vs-FEX A/B pair is still to be captured |
| Second target / profiles (Phase 1.7) | ✅ Profile-driven fingerprinting (Necesse, Songs of Syx Demo, Space Haven), generic app id, Packr `config.json` launches, fat-jar LWJGL/LibGDX detection, required-Java checks; demo + Space Haven observation/forced Packr swap validated |
| Eden Crafters (Windows-only Java, Phase 1.9) | 🟢 Investigated against the real Windows depot (`2570210`); native Linux boot proven. **E1/E2 implemented:** payload registry + run root + `NativeJvm` launcher, LWJGL 3.3.3/LibGDX 1.12.1/Matrix4 bundles, steamworks4j `1.9.0-osaris` (364 exports incl. 17 networking natives); Intel E1 run with the real pair (`Ready.`, 1.07 GB RSS) and qemu ARM fingerprint. On-device single-player (E3) and two-client co-op (E4) pending |
| `steam-proxy/` (fallback only) | ❌ Not started; likely unnecessary on Armada's ARM64 Steam |
| Manifests (`manifests/`, Armada `native-swap.json`) | ❌ Not started |
| `mock-depot/` (CI fixture) | ❌ Not started |
| CI / automated tests | ❌ Not started (Rust has 7 unit tests, run locally) |
| Armada OS integration | ❌ Not started |

## What Works Today

- A concrete, de-risked plan exists that mirrors Necesse's stack in a testable reproducer and sequences work Phase 0 → 5.
- Documentation/continuity structure in place (`doc/plans/` + committed `.clinerules/` memory bank).
- Environment rule established: the **devcontainer** (`.devcontainer/`) is the only place for toolchains; the Bazzite host stays pristine (no rpm/deb installs) and the former `ubuntu-dev2` distrobox is retired.
- A **devcontainer** (`.devcontainer/`) now carries the pinned toolchain — Temurin 17.0.21.1+2, Rust 1.96 with clippy/rustfmt/rust-analyzer and the aarch64 target, `gcc/g++/binutils-aarch64-linux-gnu`, `qemu-user-static`, ssh/rsync/jq, and X11/GL/ALSA/Pulse runtime libs. The image and its config were validated by building it and running `cargo test`/cross-build/qemu, `./gradlew installDist` against the real FAIR jar, and `necesse-sim` headless + window/GL/audio runs in-container.
- The devcontainer supports immediate Rust work and ARM64 cross-builds; `qemu-aarch64-static` is available for cheap smoke tests.
- Steam can be installed in the devcontainer on demand (`bin/install-steam.sh`, `bin/` on `PATH`); the client self-updates and reaches the login window. Login is interactive, so it is not baked into the image.
- Phase 0 facts are pinned: Linux depot 1169045 / build 27112537, game 1.4.0, Temurin 17.0.21.1+2, LWJGL 3.4.1+2 (core/glfw/opengl/openal/stb), `steamworks4j-1.10.2-FAIR` (369 JNI symbols), exact JVM flags, launch/env contract, native extraction path, and the Steam-init failure path.
- JDK 17 is installed in the devcontainer (`javac`/`javap`); the host remains untouched.
- Steamworks ARM64 is verified as official: SDK 1.63+ ships `linuxarm64`; SDK 1.64 has exact interface parity with Necesse's x86 lib and exports every `libsteam_api` symbol the JNI imports. Armada ships ARM64 Steam (`sdkarm64 -> linuxarm64`).
- `probes/necesse-sim` builds with the committed Gradle **9.7.1** wrapper and runs in the container: GLFW/OpenGL 4.6, OpenAL, gamepad enumeration, classpath-precedence report, and `/proc/self/maps` extraction proof.
- The **real game** runs in the devcontainer: `bin/run-necesse.sh` asks the running Steam client to install appid 1169040 if missing, then launches the unmodified depot with its own JRE (`17.0.21.1`), LWJGL 3.4.1+2 and FAIR Steamworks JNI. Validated: GL 4.6 on the Radeon 8060S (Mesa 25.2.8), authenticated client start, 2 Workshop mods loaded, 90 s soak → `verdict=PASS`.
- A real `SteamAPI.init()` succeeds in the devcontainer (Steam installed on demand with `bin/install-steam.sh`, logged in): `AppBuildId=27112537`, 51 achievements, 2 subscribed UGC items. A full-stack `--steam` run passes with window/GL/audio/gamepad. This is the behavioural baseline the ARM64 build must reproduce.
- `tools/target` (`check`/`deploy`/`run`/`deploy-run`/`collect`/`logs`) works end-to-end in `TARGET_LOCAL=1` mode; a `--steam-init-fail` run is correctly cut off by the timeout and recorded as exit 124.
- `swapper/nativizer` (Rust, std-only) fingerprints the installed depot as `match=true`, `decision=swap`; 48 unit tests, `cargo fmt`/`clippy` clean. Phase 1.5 added the launcher: `nativizer %command%` (observation on x86_64, swap on aarch64, forced host-JVM swap with `NATIVIZER_FORCE_SWAP=1`), runtime resolution, Steamworks `.so` shadowing, marker/early-exit supervision with `exec` fallback, and `PR_SET_PDEATHSIG`. Validated against the real depot on Intel (observation and forced swap both `verdict=PASS`, `steam=ok`).
- **Measurement (Phase 1.6)** is in the launcher: per-second game CPU/RSS/PSS/RAM %, system CPU/PSI, CPU/GPU temps, RAPL/battery/GPU watts, energy/frame and FPS (MangoHud CSV, 0.6.x dlsym chain, or `SIM_FPS` markers), with `--ignore-start`, `--json`, `--report`, `--observe` and `--no-measure`; reports are under `~/.local/state/nativizer/measure/` and re-printable with `nativizer report`. The real depot measured `fps=120.9`, RSS 2.10 GB / PSS 2.05 GB, 1.22 cores, 76.8 °C CPU, 38.8 W GPU, `steam=ok` and a complete report on `--timeout`; the aarch64 build samples under qemu; `just test` includes a headless JSON/RAM smoke assertion. MangoHud is in the devcontainer image.
- **FEX bugs have a first-class capture path**: `--fex-debug[=none|jit|tso|thunks]` forces observation, keeps the original x86 command on FEX, and writes FEX's own log, the game's stdout/stderr, `env.txt` metadata and a triage README under `~/.local/state/nativizer/fex/<appid>-<epoch>/` (`fex/last`); the child also gets `PROTON_LOG=1` for Proton titles. `just target-fex-debug` runs it on the device. 52 Rust tests; a live local run confirmed the child env (`FEX_SILENTLOG=0`, `FEX_OUTPUTLOG`, TSO flags), the tee and `decision=fex-debug`.
- **Benchmarking is a repeatable procedure, not ad-hoc numbers**:
  `.clinerules/skills/benchmarking/` defines the native-vs-FEX A/B (5 min per
  run, 30 s warm-up, same launch route, validated reports, significance
  thresholds), `scripts/compare.py` renders the Markdown table from the two
  report JSONs (`just compare-reports`), and `doc/benchmarks.md` is the single
  record (game → device → dated entry). Seeded; no A/B pair captured yet.
- **The launcher is profile/inspection-driven** (Phase 1.7): app id from Steam env/`--appid`, appmanifest/JRE/jars, `PROFILES` for Necesse, the Songs of Syx demo and Space Haven, generic Java apps inspect-only on ARM, Packr `config.json` substitution (`java <vmArgs> -cp <classPath> <mainClass>`), required Java major, fat-jar LWJGL/LibGDX detection. `bin/run-steam-game.sh` + `just games/status-game/install-game/run-game/measure-game/run-syx/measure-syx` generalize the harness. The demo (1279600, build 21240577) was measured at 60 FPS/283 MB RSS in observation and 59.8 FPS via the forced Packr swap with its Java 21.
- **Space Haven (979110, build 23680735)** is the LibGDX target: LibGDX 1.12.1 + LWJGL 3.3.6 + Linux ARM64 natives in `spacehaven.jar`, Zulu Java 8, Packr `spacehaven`. `MainClass` asks for `gdx64`/`gdx-freetype64`, so nativizer stages `swapper/native-overrides/libgdx/1.12.1/linux-arm64/` with aliases (and optional ARM Steamworks `*64.so`) ahead of `-cp`. Intel: observation 120.6 FPS/1012 MB RSS; forced host-JVM swap 120.8 FPS/718 MB, `decision=swap`, `framework=libgdx`.
- **First ARM64 device validated (Steam Frame, SteamOS/SM8650):** the aarch64
  `nativizer` runs natively and fingerprints the installed Necesse depot
  (`match=true`, `decision=swap`); Temurin 17.0.21.1+2 aarch64 is provisioned on
  the device; `necesse-sim` passes headless and windowed (zink/Turnip Adreno
  750, Mesa 27.0.0-devel, OpenAL 48 kHz, 5 natives extracted under
  `/tmp/lwjgl_steamos/3.4.1+2/arm64`); measurement reports real ARM data
  (gamescope fps source, 19-sensor CPU temperature max, devfreq GPU clock,
  `max34417` rail power, battery `max1720x`). The real depot gets through LWJGL
  once the ARM64 LWJGL natives are staged (`NATIVIZER_LWJGL_LIBS`,
  `bin/fetch-lwjgl-arm64.sh`) and now fails only on the x86
  `libsteam_api.so`/`libsteamworks4j.so`.
- **Real ARM64 Steamworks works on the Frame.** `steamworks4j-build/` builds
  `libsteamworks4j.so` from the pinned upstream tag (cloned on demand into
  `artifacts/`) plus FAIR compat code and pairs it
  with Valve's SDK 1.64 `linuxarm64` shim (369/369 exports; SDK SHA-256
  `179bfb24…`). With it installed under
  `~/.local/share/nativizer/native-overrides/steamworks4j/1.10.2/aarch64`,
  `nativizer` auto-stages it (`steamworks_lib_kind=override`): `SteamAPI_Init`
  loads `Steam/linuxarm64/steamclient.so`, the client authenticates, 2 Workshop
  items and both mods load, and the game runs natively. The whole 18-function
  FAIR surface (including SteamNetworkingMessages and the debug hook) was
  reconstructed from the Intel FAIR JNI's disassembly; the networking path
  passes a loopback probe, with a two-client play test still pending.
- **Valve's baseline confirmed as FEX:** an unmodified `steam -applaunch
  1169040` runs `FEX-Emu/fex-compat-tool … Necesse/jre/bin/java -jar
  Necesse.jar`; the guest is `FEX-Emu/usr/bin/FEX` mapping the depot's x86
  `libjvm.so` with `C1/C2 CompilerThre` active; the game log says
  `CPU: Cortex-A520` + `OS arch: amd64`; `hs_err` logs say `linux-amd64` under
  `#FEX-2612.1`. So HotSpot jits to AMD64 and FEX translates — nothing
  upstream already performs the swap. Plan for the ARM64 JNI:
  `doc/plans/steamworks4j.md`.
- `aarch64-unknown-linux-gnu` cross-build works (325 KB stripped) and runs under `qemu-aarch64-static`; the Steam Frame is now the real validation device.
- The repo **`Justfile`** (with `just` 1.59 in the image) is the everyday entry point: `just test` (PII guard + fmt/clippy/24 unit tests + sim build + headless sim run + shellcheck) passes; `just run-n-intel` and `just run-n-swapped` both reached `verdict=PASS` against the real depot (observation vs. host-JVM swap); `just run-n-arm` cross-builds and runs the aarch64 binary under qemu (`TARGET_LOCAL=1`) or on the device via the new `tools/remote/nativizer-target.sh launcher-run`.

## What's Left to Build (roadmap checklist)

### Phase 0 — Target reconnaissance (Days 1–2) — ✅ DONE 2026-12-12
- [x] `probes/inspect-necesse.sh`: depot type (Linux 1169045, no Proton prefix), exact launch flags, JRE 17.0.21.1+2, LWJGL 3.4.1+2 modules, `steamworks4j-1.10.2-FAIR`, 369 JNI symbols, `/tmp/lwjgl_*` native extraction, `SteamAPI.init()` failure behaviour.
- [x] Recorded as `doc/plans/target-spec-necesse.md` with raw hashes/symbols/ELF metadata in `doc/plans/recon/`.
- [x] Steamworks ARM64 follow-up: SDK 1.63 added `linuxarm64`; SDK 1.64 has exact interface parity with Necesse's x86 lib; Armada ships ARM64 Steam. Recorded in `doc/plans/steamworks-arm64-recon.md`.
- [ ] Re-confirm official ARM64 Steamworks init, depot selection, FEX/Gamescope specifics on Odin 3 / Retroid Pocket 6.

### Phase 1 — Build & validate `necesse-sim` (Days 3–7)
- [x] JDK 17 in the devcontainer (Temurin 17, `javac`/`javap`).
- [x] Committed Gradle **wrapper 9.7.1** (bumped from 8.14.3); scaffolded `probes/necesse-sim/` pinned to the Target Spec (LWJGL 3.4.1 x64+arm64, FAIR jar auto-detection).
- [x] Devcontainer (`.devcontainer/`) with JDK 17, Rust 1.96 + aarch64 target, cross binutils, qemu and the remote-target harness tools; built and exercised in-container.
- [x] `NecesseSim`: LWJGL load path, GLFW GL render + `GL_RENDERER`/`GL_VERSION`, gamepad polling, OpenAL tone, `SteamAPI.loadLibraries(loader)` / `restartAppIfNecessary(1169040)` / `initEx()` / `init()` + SteamUser/SteamApps/SteamUserStats/SteamUGC readout, `/proc/self/maps` extraction report.
- [x] Fault flags `--crash-early`, `--bad-jni`, `--steam-init-fail[=hang|exit]`, `--slow-start`.
- [x] Full-stack + Steamworks run validated on Intel; `tools/target` harness validated in local mode.
- [ ] Build `libsteamworks4j.so` for aarch64 from 1.10.2 source, linked against **Valve's official SDK 1.64 ARM64 `libsteam_api.so`**; diff the 369 JNI exports.
- [ ] `mock-depot/` with x86_64 JRE for wrapper/fingerprint tests.
- [ ] Baseline run under FEX-Emu; then native ARM64 run with official ARM64 Steamworks.
- [ ] Validate on Odin 3 / Retroid Pocket 6: official ARM64 Steamworks init, rendering, `drm_info` direct scanout, gamepad, audio; A/B Freedreno vs. Zink.

### Phase 1.5 — First real `nativizer` (Intel runtime swap) — ✅ DONE 2026-12-12
- [x] `swapper/src/launch.rs`: wrapper mode (`nativizer %command%`, `run -- <cmd>`), host-arch decision matrix, runtime resolver (`NATIVIZER_JAVA` → `~/.local/share/nativizer/runtimes/*/bin/java` arch-checked → system JVM), `LD_PRELOAD`/`LD_LIBRARY_PATH` sanitising.
- [x] Watchdog: known failure markers (`Could not load platform`, `UnsatisfiedLinkError`, `SteamAPI.init=false`, `steamfailed`), 10 s early-exit window, `exec` fallback, `NATIVIZER_NO_FALLBACK`, `PR_SET_PDEATHSIG`.
- [x] Steamworks `.so` shadowing via `NATIVIZER_STEAMWORKS_LIB` into the LWJGL extraction dir (`NATIVIZER_EXTRACT_DIR`/`NATIVIZER_LWJGL_VERSION` overrides).
- [x] Logs (`last-run.log`, `last-fallback.log`), stderr facts, 24 unit tests, fmt/clippy clean, aarch64 cross-build + qemu fallback check.
- [x] `bin/run-necesse.sh --nativizer`, `doc/user-guide.md`, README/build-and-test updates.
- [x] Intel validation: real depot observation `PASS`; forced host-JVM swap `PASS` with Steamworks ok; sim swap `PASS`; crash/marker fallbacks; 0.15 s hang kill; no orphaned child after timeout.
- [ ] ARM64: rebuild the Steamworks pair, ship the ARM64 runtime through `SIM_PREEXTRACT`/runtime dir, validate on the Odin 3 (Phase 2).

### Phase 1.6 — Measurement & reporting (implemented 2026-12-12)
- [x] `swapper/src/measure.rs`: CLI/options, process-tree sampler (`/proc` stat/IO/smaps, `/proc/stat`, PSI, meminfo, cpufreq, hwmon/thermal, RAPL, battery, GPU), MangoHud CSV/marker FPS, text/JSON/CSV reports, checkpoints, `nativizer report`.
- [x] `launch.rs`: shared observation/swap spawn+supervise path, SIGTERM/INT/HUP report-before-exit, MangoHud preload injection (0.6.x dlsym chain), fallback reports.
- [x] `main.rs`: leading measurement flags + `report`; `--observe` on aarch64; `--no-measure`.
- [x] `probes/necesse-sim` prints `SIM_FPS`; devcontainer `mangohud`; `just test` smoke + `measure-sim`/`measure-intel`/`measure-swapped`/`report`.
- [x] Validated: 41 unit tests, sim marker/MangoHud, real depot FPS/RAM/CPU/temps/power with `steam=ok`, complete report on `--timeout`, aarch64 qemu measurement.
- [ ] On-device sensor/battery/GPU-busy verification; true per-frame 1% lows (future).

### Phase 1.7 — Second target and profile generalization (implemented 2026-12-12)
- [x] Profile-driven fingerprinting: app id from Steam env/`--appid`, `PROFILES` (Necesse, Songs of Syx Demo), generic Java fallback, fat-jar LWJGL/steamworks detection, Packr `config.json` parsing, ELF JRE arch fallback.
- [x] Launcher support for Packr commands (substitute `java <vmArgs> -cp <classPath> <mainClass>`), profile Java-major enforcement (`runtime-too-old`), `unverified-profile` on aarch64 unless forced.
- [x] Generic harness `bin/run-steam-game.sh` + Just recipes (`games`, `install-game`, `status-game`, `run-game`, `measure-game`, `run-syx`, `measure-syx`); recon script accepts any `APPID`.
- [x] Songs of Syx demo (1279600): installed, observed (60 FPS, 283 MB RSS, 1.07 cores), forced Packr swap with demo Java 21 (59.8 FPS, `decision=swap`, `launcher=packr`).
- [x] Space Haven (979110): LibGDX 1.12.1 + Linux ARM64 natives detected, `spacehaven` Packr swap, ARM64 override staging (`gdx64` aliases), Intel observation/forced swap validated.
- [ ] On ARM: Java 21 runtime, verify whether the demo's bundled Steamworks JNI initializes (shadow ARM64 pair if so), run `--observe` vs swap A/B.
- [ ] On ARM: verify Space Haven's staged LibGDX override and whether its Steamworks4j 1.10.0 x86 JNI absence is graceful; supply an ARM64 pair via `NATIVIZER_STEAMWORKS_LIB` for Steam features.

### Phase 1.8 — First on-device ARM64 session: Steam Frame (2026-12-12)
- [x] Generalize the harness: `tools/odin` → `tools/target` (`TARGET_*`, legacy
      `ODIN_*` aliases, artifacts under `artifacts/target/`, ControlMaster,
      explicit env forwarding), new `provision-java` and `game-run` commands.
- [x] Provision the pinned ARM64 Temurin 17 JRE on the device (SHA-256 checked).
- [x] `nativizer version`, `env`, `fingerprint --appid 1169040` on-device
      (`match=true`, `decision=swap`).
- [x] `necesse-sim`: headless PASS; windowed PASS on gamescope (`:1`) with
      zink/Turnip Adreno 750 and OpenAL; natives extracted to arm64.
- [x] Measurement on ARM: gamescope stats FPS source, flat MangoHud discovery,
      19-sensor CPU temperature, devfreq GPU clock/temp, rail power.
- [x] LWJGL ARM64 native override (`NATIVIZER_LWJGL_LIBS`,
      `bin/fetch-lwjgl-arm64.sh`); real depot now fails only at Steamworks.
- [x] `steam-stub/` fake Steamworks JNI + `nativizer --steam-stub`; the real
      depot now reaches its menu natively on the Frame (no Steam features).
      Measured 1.14 cores / 2.10 GB RSS / 11.5 W over 182 s.
- [x] ARM64 `libsteamworks4j.so` + SDK 1.64 `libsteam_api.so`
      (`steamworks4j-build/`, 369/369 exports); on the Frame the game loads
      `linuxarm64/steamclient.so`, authenticates, loads 2 Workshop items + mods
      and runs natively (1.18 cores, 2.49 GB RSS over 50 s).
- [x] `SteamNetworkingMessages` + all other FAIR-only functions implemented in
      `fair-compat.cpp` (behavior reconstructed from the Intel FAIR JNI);
      validated by `probes/NetworkingProbe.java` (send→OK, receive 1 message,
      callbacks/hook fire).
- [ ] Two-client Steam P2P multiplayer play test (host/join between two ARM64
      clients).
- [ ] Steam launch-option wiring for the FEX baseline A/B and gamescope
      `focus=<appid>` FPS attribution on real games.

### Phase 1.9 — Windows-only Java: Eden Crafters (investigated 2026-12-13)
- [x] Inspect the real Windows depot (`2570210`, build `26836948`): custom
      `AlchemistLauncher` EXE (`-Xmx8G`), `AlchemistPGjar`, Oracle JDK 17.0.2
      Windows, libs/*.dll; LibGDX **1.12.1** (patched `Matrix4`), LWJGL
      **3.3.3**, steamworks4j **1.9.0** (patched `SteamNetworkingSockets` with
      17 natives, needed on the first render frame).
- [x] Native Linux x86_64 proof: LWJGL3 window, GL 4.6, shaders, world, `Ready.`
      with a run root (cwd symlink farm + real `libs/`), stock `Matrix4` class
      shadow, dev-only `SteamNetworkingSocketsNative` no-op, SDK 1.53 shim, and
      `-Duser.language/-Duser.country`. Depot untouched; saves land in
      `~/.edencrafters`. Record: `doc/plans/target-eden-crafters.md`.
- [x] E1: `LauncherKind::NativeJvm` + run-root staging + class shadow + locale
      backfill + 64-suffixed Steamworks names; payload-bundle registry
      (ver/arch/checksum as data, replacing the ad-hoc resolvers); Intel run
      through `nativizer` with the real `1.9.0-osaris` x86_64 pair.
- [x] E2: `lwjgl` 3.3.3 and `libgdx` 1.12.1 bundles (Maven `natives-desktop`),
      Matrix4 shadow bundle, `steamworks4j-build --variant osaris-1.9.0`
      (SDK 1.64, 364 exports incl. the 17 networking natives), Space Haven's
      upstream `1.10.0` pair; ARM64 payloads verified and qemu fingerprint
      (`match=true`, `decision=swap`).
- [ ] E3: on-device single-player + save bridge + measurement.
- [ ] E4: the 17 networking natives + two-client Steam P2P co-op test.
- [ ] E5: generalize the Windows-EXE + sibling-JAR layout in
      `bin/run-steam-game.sh`; demo (`2973900`) / prologue (`2811830`) profiles.

### Phase 2 — Manual native run of real Necesse (Week 2)
- [x] Intel baseline for the real game: `bin/run-necesse.sh` installs the depot on demand and launches it in the devcontainer (validated: GL 4.6, Steamworks auth, Workshop mods, 90 s soak).
- [ ] Minimal shell harness applying probe-proven runtime + env to untouched `Necesse.jar`.
- [ ] Verify menus, world load, controller, audio, save continuity.
- [ ] FEX vs. native benchmarks: cold launch, late-game 25+ settler CPU stress, 60 FPS wattage soak, `perf` flamegraphs, `mangoapp` frametimes.

### Phase 3 — Production `nativizer` + watchdog (Weeks 3–4)
- [ ] Fingerprinter, runtime cache resolver, save bridge, `LD_PRELOAD` sanitizer, 10 s watchdog with automatic FEX fallback.
- [ ] Probe-driven test suite (`--crash-early`, `--bad-jni`) wired into CI.
- [ ] Steam launch-option and `/usr/libexec/armada/armada-game-launch` integration.

### Phase 4 — Steamworks fallback & Armada integration (Weeks 5–6)
- [ ] Primary: official SDK 1.64 ARM64 `libsteam_api.so` + rebuilt ARM64 JNI on Armada's ARM64 Steam client. Validate SteamID, achievements, Workshop, lobbies.
- [ ] Fallback only: `steam-api-proxy-x86_64` + ARM64 shim for x86-only Steam environments.
- [ ] Align manifest format with `/etc/armada/game-tweaks.json`; ship verified profiles.

### Phase 5 — Generalization (Week 7+)
- [ ] Java/LWJGL: Slay the Spire, Project Zomboid, Songs of Syx, Starsector.
- [ ] LÖVE2D: Balatro.
- [ ] .NET/FNA/MonoGame: Stardew Valley, Celeste, Terraria.
- [ ] Unity 6 Mono: Core Keeper, Hollow Knight: Silksong (OverlayFS swap of Windows ARM64 `UnityPlayer.dll` + `mono-2.0-bdwgc.dll`).

## Known Issues & Risks

| Risk | Impact | Mitigation / plan |
| --- | --- | --- |
| ARM64 Steamworks availability | **Resolved for ARM64 Steam clients:** Valve ships `linuxarm64` since SDK 1.63; SDK 1.64 matches the game's interfaces; Armada ships ARM64 Steam. x86-only Steam environments still need fallback. | Pin SDK 1.64 ARM64 `libsteam_api.so`; rebuild the FAIR JNI; verify init on-device; use stub/proxy only if the Steam client is x86-only. |
| Official ARM64 `libsteam_api.so` vs. Armada's `steamclient.so` | Init/path/interface mismatch could still fail | Test with an ARM64 `SteamInitProbe`; verify `.steam/sdkarm64` loading; 1.64 interface versions match the game. |
| `steamworks4j-1.10.2-FAIR` is a custom build; patches unknown | ARM64 JNI may miss Fair-specific symbols | Rebuild from 1.10.2 source; diff exported `Java_*` symbols against `doc/plans/recon/steamworks4j-1.10.2-FAIR.x86_64.jni-symbols.txt`. |
| Failed `SteamAPI.init()` hangs on a Swing `NoticeJFrame` + dispose NPE | Wrapper must not wait for process exit | Watchdog must detect early failure (<1 s) and fall back without waiting; avoid orphan dialogs. |
| Save-tree divergence (Proton vs. native paths) | Data loss / split worlds | Backup-before-reconcile save bridge; single canonical tree for both launch paths. |
| Gamescope direct scanout breakage; depot GLFW is X11-only | Stutter/extra copy, poor battery | Strip x86 `LD_PRELOAD`, no nested gamescope, MangoHud hidden, use XWayland for v0.1, measure `drm_info`; Wayland GLFW build only if needed. |
| Freedreno vs. Zink/Turnip differences on Adreno 740/830 (e.g. UBWC modifiers) | Rendering/scanout glitches | Probe A/B matrix incl. `TU_DEBUG=noubwc`. |
| Mesa/gallium instability (depot contains `hs_err_pid6777.log`: SIGSEGV in `libgallium-25.2.4.so` after 14 min) | Random crashes mid-game | Long soak tests, Freedreno/Zink A/B, driver pinning on Armada OS. |
| FEX software TSO overhead | Perf claims hard to quantify | Benchmark CPU-heavy late-game scenario, not just menus. |
| Version drift after game updates | Silent breakage | Strict match on `(appid, buildid, lwjgl version, steamworks4j version, steamworks SDK/libsteam_api version)` → automatic fallback; fingerprint must stay <20 ms. |
| Host is x86_64 without an ARM64 JNI toolchain | Cannot build/test natively | Devcontainer ships the JDK, `aarch64-linux-gnu-gcc` and clang-capable `build-essential`; containerized builds + `qemu-aarch64` smoke tests + on-device validation. |
| Probe requires copyrighted game assets | CI cannot use real depot | `mock-depot/` fixture with x86_64 JRE. |
| `build.gradle`'s upstream `steamworks4j 1.10.0` fallback is not API-compatible with the sim | The documented "compile check" path actually fails to compile without the FAIR jar (`SteamApps(null)`, no-arg `getNumSubscribedItems()` are FAIR-only) | Supply `probes/necesse-sim/libs/steamworks4j-1.10.2-FAIR.jar` or build with `-PnecesseDir=`; the devcontainer README/post-create say so. Fix or remove the fallback next time `build.gradle` is touched. |

## Evolution of Decisions

- 2026-12-12 — Proposal revised (per the idea doc) from "debate against the full game" to **probe-first**: a `necesse-sim` reproducer becomes the primary dev sandbox and regression suite.
- 2026-12-12 — Old "Section 7 recon" promoted to **Phase 0** so reconnaissance drives all downstream version pinning.
- 2026-12-12 — Roadmap renumbered Phase 0–5 with the Steamworks IPC proxy split into v0.1 stub then v0.2 proxy.
- 2026-12-12 — Memory bank established; implementation language choice (Rust vs. Go) left open.
- 2026-12-12 — **Host installs forbidden** (Bazzite rpm-ostree). *(Historical: deb/apt needs initially ran in the `ubuntu-dev2` distrobox; the devcontainer superseded it on the same day — see the last entry.)*
- 2026-12-12 — `.clinerules/` committed as `04d80f1 add bank`.
- 2026-12-12 — **Phase 0 completed.** Verified AppID 1169040, Linux depot 1169045, build 27112537; actual stack is Temurin 17.0.21.1+2 + LWJGL **3.4.1+2** + custom **steamworks4j 1.10.2-FAIR** (superseding the proposal's 3.3.x / stock steamworks4j assumption).
- 2026-12-12 — **Steamworks is mandatory at startup** (no `--nosteam`/offline); v0.1 plan changed from "offline/LAN stub" to "stub that makes init succeed and survives startup API calls".
- 2026-12-12 — JDK 17 installed in `ubuntu-dev2`; Gradle wrapper still to be added for the probe.
- 2026-12-12 — `doc/plans/idea.md` reconciled with Phase 0: pinned stack, no-offline Steamworks requirement, `-datadir`/native-loader corrections, updated probe/watchdog design, and a post-recon feasibility verdict with kill/continue criteria.
- 2026-12-12 — **Steamworks ARM64 is official.** SDK 1.63 added `linuxarm64`/`androidarm64`; SDK 1.64 has exact interface parity with Necesse's x86 lib; SDK 1.65 adds Steam Frame hardware APIs. Armada ships ARM64 Steam. The v0.1 plan changes from “write a stub” to “use official SDK 1.64 ARM64”; stub/proxy becomes fallback for x86-only Steam.
- 2026-12-12 — **Project renamed to `nativizer`.** The `armada-native-swap` working name is retired everywhere (docs, memory bank, recon script, XDG paths under `~/.config|share|state/nativizer/`). Added a friendly `README.md` and the GPL-3.0 `LICENSE` at the repo root.
- 2026-12-12 — **The reproducer is now `necesse-sim`.** `probes/necesse-probe` was renamed to `probes/necesse-sim` (the old name survives only as a historical note) and implemented with a committed Gradle 8.14.3 wrapper, a `nativizer.sim` package, structured results (`result.json`) and fault injection.
- 2026-12-12 — **Steamworks subsystem is opt-in in the sim** (`--steam`, `--steam-optional`), because headless CI runs cannot depend on a logged-in Steam client; `--steam-init-fail` remains for watchdog tests.
- 2026-12-12 — **Target testing gets its own harness** (`tools/target`), not ad-hoc ssh commands: artifacts are always collected, and `TARGET_LOCAL=1` makes the flow testable without the device.
- 2026-12-12 — **Rust is confirmed as the launcher language in practice** (`swapper/` crate, std-only, `cargo fmt`/`clippy`/`test` clean), with the ARM64 cross-build path proven.
- 2026-12-12 — **Day-to-day builds move to a devcontainer.** The cloned `.devcontainer/` was rewritten for this project: Temurin 17, Rust 1.96 + aarch64 toolchain, qemu, ssh/rsync/jq, GL/X11/audio libs; the template's Python/astropy/Siril/Chrome/Homebrew/flatpak/Jekyll/`just` stack was removed. The rule against host package installs is unchanged.
- 2026-12-12 — **`just` becomes the task runner.** `.devcontainer/Dockerfile` pins `just` 1.59.0 (upstream musl tarball + `SHA256SUMS`, since noble ships 1.21) and the root `Justfile` wraps the loop: `just test`, `just build-{sim,launcher,launcher-arm}`, `just run-n-intel`, `just run-n-swapped`, `just run-n-arm`. `tools/target` gained `launcher-run` so the ARM64 launcher can be exercised off- and on-device like the sim.
- 2026-12-12 — **Distrobox is deprecated; the devcontainer is the dev environment.** `environment-rules.md` now points everything at `.devcontainer/` (no `ubuntu-dev2`, no `ODIN_BOX`-era helper), `tools/remote/nativizer-target.sh` runs `build` and `TARGET_LOCAL=1` directly in the current container, and the READMEs/`doc/plans/build-and-test.md` dropped their `distrobox enter` prefixes. *(Superseded later the same day: Steam is installed on demand with `bin/install-steam.sh` instead of being absent or baked in.)*
- 2026-12-12 — **Gradle wrapper bumped to 9.7.1** (`d2a453c`) and the Cline extension was added to the devcontainer.
- 2026-12-12 — **PII purge + history rewrite.** A Steam account ID/SteamID64 and the Steam login name had leaked into docs and memory-bank notes. Redacted them, added `.clinerules/privacy-rules.md` and `tools/check-no-pii.sh`, and rewrote local history (`git filter-branch --tree-filter`) over `refs/heads/main` and the Cline checkpoint refs. Consequence: every commit from `phase 0 recon` onward was renumbered (`089141c` → `d2a453c`, `86f0217` → `1194827`, `061ef5b` → `108d49e`); SHAs before the leak (`ede9bcd`, `04d80f1`, `d8e4ff3`) are unchanged. The branch was force-pushed the same day (`origin/main` `86f0217` → `39bc8ce`) and the old objects pruned locally; the pre-purge rollback bundle is kept (git-ignored) in `artifacts/` and can be deleted.
- 2026-12-12 — **Roadmap gains Phase 1.5.** `doc/plans/idea.md` now puts the first real `nativizer` implementation between the sim milestone and the on-device launch: the launcher is invoked as `nativizer %command%`; on Intel it is observation-only by default (fingerprint + `exec` the original command) and swaps in a host JVM (and optionally an alternative Steamworks `.so` pair) only under the developer env flag `NATIVIZER_FORCE_SWAP=1`, which proves the swap mechanism — same-arch, so not the ARM64 perf claim — against `necesse-sim` first and the real depot second. `doc/user-guide.md` is a Phase 1.5 deliverable. Flags and behaviour are specified, not yet implemented.
- 2026-12-12 — **Phase 1.5 implemented and validated on Intel.** `swapper/src/launch.rs` now provides wrapper mode, the host-arch decision matrix (`inspect-only` on x86_64, swap with `NATIVIZER_FORCE_SWAP=1`, ARM64 swap on aarch64), runtime resolution with arch checks, env sanitising, Steamworks `.so` shadowing, failure-marker/early-exit supervision with `exec` fallback, `PR_SET_PDEATHSIG`, and logs under `~/.local/state/nativizer/`. The real depot passed observation and forced-host-JVM runs (`verdict=PASS`, `steam=ok`), the sim passed forced-swap and fault-injection runs, and the aarch64 cross-build falls back cleanly under qemu. `bin/run-necesse.sh --nativizer` and `doc/user-guide.md` landed with it; ARM64 is now purely a Phase 2 payload problem.
- 2026-12-12 — **Steam is installed on demand, not baked in.** `bin/install-steam.sh` enables i386, installs `steam-installer`, links `steam`, and `bin/` is on `PATH` (`on-shell-start.sh` + `remoteEnv`). Client state is container-local, so a rebuild re-installs and re-logs in.
- 2026-12-12 — **Steamworks verified in the devcontainer.** With Steam installed on demand (`bin/install-steam.sh`) and logged in, `necesse-sim` passes `--steam-optional` and a full-stack `--steam` run: `initEx=OK`, `init=true`, AppBuildId 27112537, 51 achievements, 2 UGC, plus window/GL/audio/gamepad. This restores the pre-container Intel baseline inside the container.

- 2026-12-12 — **Phase 1.6 implemented: measurement & reporting.** The launcher now samples the supervised game at 1 Hz and reports CPU/RAM (RSS, PSS, approximate % of physical), CPU/GPU temperatures, power/energy and FPS (host-arch MangoHud CSV, with the 0.6.x dlsym preload chain, or in-band `SIM_FPS` markers). Observation mode supervises+measures by default; `--no-measure` restores the old `exec`, `--observe` forces the FEX baseline on aarch64, `--ignore-start` defaults to 10 s, `--json` keeps stdout parseable and `nativizer report` re-prints the last report. A SIGTERM/INT/HUP handler writes the final report before exiting and a 15 s checkpoint survives hard kills. Validated on the real depot (fps 120.9 via MangoHud, RSS 2.10 GB / PSS 2.05 GB, 1.22 cores, 76.8 °C, 38.8 W GPU, `steam=ok`) and under qemu; `just test` gained a headless JSON/RAM smoke assertion and `measure-sim`/`measure-intel`/`measure-swapped`/`report` recipes. Plan: `doc/plans/measure.md`.

- 2026-12-12 — **Phase 1.7: profile/inspection-driven launcher + Songs of Syx demo.** Replaced the Necesse-only constants with a `PROFILES` table and `--appid`/Steam-env resolution; added generic JRE/jar/fat-jar inspection, Packr `config.json` parsing and Java-command substitution, a required-Java check, and an `unverified-profile` guard on aarch64. `bin/run-steam-game.sh` plus generic Just recipes handle any Steam app; `probes/inspect-necesse.sh` accepts any `APPID`. Installed the demo (1279600, build 21240577) and validated observation (60 FPS, 283 MB RSS, 1.07 cores) and the forced Packr swap with its Java 21 (59.8 FPS, `decision=swap`, `launcher=packr`). 41 unit tests; `just test` green. Also moved SteamDB capture HTMLs that contained a SteamID out of `doc/owned/` into git-ignored `artifacts/owned/` and staged the removal.

- 2026-12-12 — **Space Haven brings LibGDX into the launcher.** appid `979110`
  (build `23680735`) is a verified Packr/LibGDX profile. Inspection detects
  `com/badlogic/gdx`, LibGDX `1.12.1`, and the ARM64 natives the game bundles;
  because Space Haven asks LWJGL for `gdx64`/`gdx-freetype64`, aarch64 swaps stage
  `swapper/native-overrides/libgdx/1.12.1/linux-arm64/` with aliases ahead of the
  classpath (and accept `NATIVIZER_LIBGDX_LIBS`). Intel observation/forced swap
  passed; the bundled Steamworks4j 1.10.0 remains x86-only.

## Immediate Next Actions

1. Review/commit this batch: `steamworks4j-build/` (+ on-demand upstream clone), `steam-stub/`,
   `--steam-stub`, measurement/gamescope work, `tools/target`, docs and memory
   bank.
2. Two-client Steam P2P play test on ARM64 (host/join with two devices) to
   exercise `SteamNetworkingMessages` beyond the loopback probe.
3. Add a Java 21 ARM runtime for the Syx profile and check whether the demo's
   bundled Steamworks JNI initializes on ARM (it can reuse the ARM64 pair).
4. On ARM, run Space Haven with the staged LibGDX override; confirm the bundled
   Steamworks4j absence is graceful or supply the ARM64 pair.
5. Re-check depot selection and FEX/Gamescope/scanout on Odin 3 / Retroid Pocket 6; run `just run-n-arm -- --observe --measure ...` for the FEX baseline and the Syx demo once a Java 21 ARM runtime is installed.
5. On-device: verify the battery/temperature/GPU-busy sensors and the A/B report delta; extend measurement with true per-frame timing if needed.
6. Decide the history remediation for the SteamID in the `doc/owned` capture commit (privacy-rules: rewrite affected refs and force-push) now that the files are out of the worktree.
