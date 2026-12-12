# Plan: First ARM64 target — Steam Frame (SteamOS, Snapdragon/Adreno)

Status: **active** (first device testing). Companion docs:
`doc/plans/idea.md` (phases), `doc/plans/build-and-test.md` (commands),
`doc/plans/measure.md` (measurement design).

## 1. Goal

Prove the project on real ARM64 hardware, in this order:

1. The Rust `nativizer` binary runs natively and fingerprints the real
   installed depot on the device.
2. A native ARM64 JVM runs our own code (`necesse-sim`) with the pinned
   LWJGL/natives path, headless first, then on the gamescope display.
3. Measurement works on ARM: FPS, CPU/RSS, temperatures, power. Fix the gaps
   the device exposes (no RAPL, no `gpu_busy_percent`, flat MangoHud paths,
   gamescope `stats.pipe`).
4. The real *Necesse* depot starts through `nativizer` far enough to show the
   remaining blockers (ARM64 `libsteamworks4j.so`, ARM64 LWJGL natives) and to
   exercise the logged fallback.

The harness must stop being "odin": it drives **any** remote target
(`tools/target/target.sh`, `TARGET_*`, artifacts under `artifacts/target/`).

## 2. Device facts (captured 2026-12-12)

| Fact | Value |
| --- | --- |
| Access | `ssh steamos@frame` (no password; key already installed) |
| OS / kernel | SteamOS (holo, Arch-based), `7.2.0-g72c2485b7cd2` |
| CPU/GPU | Snapdragon class SoC, Adreno GPU (`gpuss-0..4-thermal`), 8 CPUs |
| RAM | 16 GB (`MemTotal: 16033352 kB`), ~9.6 GB available at idle |
| Graphics stack | `gamescope --backend openvr --xwayland-count 2 --mangoapp`, Xwayland displays `:0`/`:1`, Steam Game Mode running |
| Steam | `~/.local/share/Steam`, ARM64 runtime (`linuxarm64`, `sdkarm64`), appid 1169040 **Necesse installed** (depot has x86 JRE 17 + `lib/`, plus old `hs_err_pid*.log`s) |
| System Java | **none** (`java: command not found`) — needs a provisioned ARM64 JRE |
| FEX | `steamapps/common/FEX-Emu` exists, but no `binfmt_misc` handler in a plain ssh shell: the depot's x86 `jre/bin/java` cannot be exec'd directly; only Steam launches x86 games under FEX |
| Sensors | ~48 thermal zones (`cpu0..7`, `cpuss0..3`, `gpuss0..4`, `ddr`, `pm8550*`), hwmon rails `max34417_9_*` with `power1_input` (µW), battery `max1720x_bat_7-36` (`current_now`+`voltage_now`, `capacity`, no `power_now`, currently `Charging`) |
| GPU counters | no `/sys/class/kgsl`, no `gpu_busy_percent`; `/sys/class/devfreq/3d00000.gpu/{cur_freq,max_freq}` (310/903 MHz) |
| FPS source | **gamescope `stats.pipe`**: `$XDG_RUNTIME_DIR/gamescope-stats/stats.pipe` → `fps=<fps>` + `focus=<appid>` about once per second (passive, no injection) |
| MangoHud | `/usr/lib/libMangoHud.so`, `libMangoHud_shim.so`, `libMangoHud_opengl.so` (flat `/usr/lib`, not `/usr/lib/mangohud`) |

## 3. What this changes in the product

These are real gaps the device exposes, not just harness plumbing:

1. **FPS: add a gamescope source.** Read `gamescope-stats/stats.pipe`
   non-blocking, parse `fps=`/`focus=`, trust `fps` only while `focus` matches
   the expected app id (Steam env), and report `focus` coverage. This avoids
   injecting MangoHud into a gamescope/mangoapp session and works for any
   Steam-launched game. `--fps=auto` prefers gamescope > MangoHud > marker.
2. **MangoHud discovery**: include flat `/usr/lib` and `/usr/local/lib`
   (SteamOS/Arch layout) in addition to the `.../mangohud` subdirectories.
3. **CPU temperature**: with no CPU hwmon, aggregate all `cpu*`/`cpuss*`
   thermal zones and report the hottest core (`thermal:cpu* (N zones, max)`)
   instead of the first matching zone.
4. **GPU**: build a GPU sensor from `devfreq` (`cur_freq`, `max_freq`) when
   there is no `amdgpu`/`i915` hwmon, and take the temperature from the
   `gpuss*`/`gpu*` thermal zones. Busy % stays unavailable (no kgsl) and the
   report says so.
5. **SoC power**: sum `max34417`-style hwmon `power1_input` rails when RAPL is
   absent (`power1_input` is µW). Battery stays the preferred basis while
   discharging; the rails cover docked/charging runs (this device idles at
   ~6.5 W of rails).
6. **Provisioning**: a pinned ARM64 Temurin JRE download
   (`provision-java`), because the device has no system JVM.

## 4. Deliverables

### 4.1 Harness — `tools/target/` (renamed from `tools/odin/`)

* `target.sh` with `TARGET_HOST`/`TARGET_USER`/`TARGET_SSH_OPTS`/
  `TARGET_WORKDIR`/`TARGET_TIMEOUT`/`TARGET_ARTIFACTS`/`TARGET_LOCAL`;
  `ODIN_*` still honoured as deprecated aliases.
* Commands: `build`, `check|facts`, `deploy`, `run`, `deploy-run`,
  `launcher-run`, **`game-run`** (real depot through nativizer),
  **`provision-java`**, `collect`, `simlog`, `shell`, `logs`.
* Remote scripts (streamed over ssh): `facts.sh`, `run-sim.sh`,
  `run-launcher.sh`, **`run-game.sh`**, **`provision-java.sh`**.
* Artifacts under `artifacts/target/<ts>-<cmd>/`.

### 4.2 Runtime provisioning

```bash
tools/target/target.sh provision-java      # Temurin 17.0.21.1+2 aarch64 JRE
```

Pinned release, SHA-256 checked on the device, extracted to
`~/.local/share/nativizer/runtimes/temurin-17.0.21.1+2-aarch64/`, which is
exactly where `resolve_runtime` looks first.

### 4.3 Validation matrix

| # | Command | Pass condition |
| --- | --- | --- |
| 1 | `target.sh check` | `machine aarch64`, Steam root, `necesse-dir`, `sdkarm64`, gamescope stats, sensors reported |
| 2 | `target.sh provision-java` | `java -version` = 17.0.21.1+2 on the device |
| 3 | `target.sh launcher-run -- version` | `nativizer 0.1.0` |
| 4 | `target.sh launcher-run -- fingerprint --appid 1169040` | `match=true`, `decision=swap` |
| 5 | `target.sh deploy-run -- --headless --no-steam --no-audio` | `SIM_RESULT`, exit 0 |
| 6 | headless sim under nativizer measurement | JSON report with `fps`, `cpu_cores`, RSS, temps, rail power |
| 7 | windowed sim on `DISPLAY=:1` with `--fps=gamescope` | gamescope fps source, `focus` coverage recorded |
| 8 | `target.sh game-run --appid 1169040` | fingerprint + swap attempt on the real depot; expected blocker: ARM64 steamworks JNI / LWJGL natives; fallback logged, depot untouched |

## 5. Known blockers after this phase

* `libsteamworks4j.so` for aarch64 must be rebuilt from 1.10.2 source against
  Valve's SDK 1.64 ARM64 `libsteam_api.so` (369 exports to diff). Until then
  the real game cannot pass `SteamAPI.init()` natively and must fall back.
* LWJGL 3.4.1 ARM64 natives must be staged ahead of the depot's x64 natives
  (same mechanism as the LibGDX override: a staged dir + `java.library.path`).
* Launch-option wiring (`nativizer %command%`) needs a Steam restart; a
  `game-run` from ssh proves the command line but not the Steam-launched env.
* FEX baseline A/B requires launching through Steam (no `binfmt_misc` handler
  for a plain ssh shell).

## 6. Findings log (first session, 2026-12-12)

Harness: `tools/target/target.sh` works over ssh (`TARGET_HOST=frame`). Two
harness fixes were needed:

* **SSH control master.** The first connection to the Frame costs ~14 s; every
  later `ssh`/`rsync` takes milliseconds with `ControlMaster=auto
  ControlPath=~/.ssh/control-%r@%h:%p ControlPersist=120` (now the default).
* **Remote paths.** `~/...` paths passed through `ssh` are literal; the remote
  scripts expand them, and `SIM_*`/`GAME_*` are forwarded explicitly.

| # | Result |
| --- | --- |
| 1 | `check`: aarch64, SteamOS/holo, SM8650, 8 CPUs, 15.3 GB, appid 1169040 build 27112537, `sdkarm64`, `/dev/dri/card0+renderD128`, gamescope stats pipe, 3 `max34417` rails, `max1720x` battery, `/usr/lib/libMangoHud_shim.so` |
| 2 | `provision-java`: Temurin **17.0.21.1+2 aarch64** (same build as the depot), SHA-256 verified, in `~/.local/share/nativizer/runtimes/` |
| 3 | `launcher-run -- version`: `nativizer 0.1.0` native |
| 4 | `launcher-run -- fingerprint --appid 1169040`: `match=true`, `decision=swap` |
| 5 | headless sim: `overall=PASS` (env/classpath), native LWJGL arm64 jars winning on the classpath |
| 6 | windowed sim: window 1280x720 PASS, **GL PASS: zink Vulkan 1.4 / Turnip Adreno 750 / Mesa 27.0.0-devel**, OpenAL Soft 48 kHz PASS, 5 natives extracted to `/tmp/lwjgl_steamos/3.4.1+2/arm64` |
| 7 | measured sim through nativizer: `fps_source=gamescope`, 14 samples, 147 MB RSS / 127 MB PSS, 0.04–0.05 cores, CPU 51.1 °C avg / 58.3 °C max over **19 cpu/cpuss sensors**, GPU **373 MHz avg / 46 °C** via devfreq, **7.3 W SoC** (rails), 0.083 J/frame |
| 8 | real depot swap: fingerprint/runtime/staging all correct; without LWJGL staging `Failed to locate library: liblwjgl.so`; **with `native-overrides/lwjgl/3.4.1/linux-arm64` staged the game reaches `SteamPlatform.initialize` and fails only on `libsteam_api.so`** (x86 in the FAIR jar) |

Measurement lessons:

* **gamescope fps is the compositor rate unless `focus=` matches.** For a
  non-Steam window the pipe reports `focus=0` and the display rate (~88–105
  fps while the sim rendered 60). With `SteamAppId` set (real games, `game-run`)
  the fps is gated on `focus == appid`; otherwise a warning says so.
* **CPU temperature needed aggregation**: 19 `cpu*_thermal`/`cpuss*` hwmons
  exist; the hottest is reported (`hwmon:cpu*/cpuss* (19 sensors, max)`).
* **GPU has no busy counter** (no kgsl, no `gpu_busy_percent`): report devfreq
  clock (310–903 MHz) + `gpuss` temperature and warn that busy % is missing.
* **Power is rail-based when docked**: battery is `Full`/charging so `power_now`
  is meaningless; the `max34417` rails (µW) are summed → ~6–7 W idle SoC power.
* **OpenAL teardown crash**: after a successful window/GL/audio run the JVM
  sometimes SIGSEGVs in `libopenal.so` during shutdown (exit 134 / 1). The
  sim's `overall=PASS` and the report are written first; still a real risk for
  "quit the game" behaviour on this driver stack. Not yet investigated.

Remaining blocker for a native Necesse run: the **ARM64 `libsteamworks4j.so` +
Valve's SDK 1.64 ARM64 `libsteam_api.so`** (the game's own loader asks LWJGL for
`steam_api`). Everything else on the ARM side is now proven.

