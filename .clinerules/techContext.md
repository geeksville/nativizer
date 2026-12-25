# Tech Context

## Intended Technology Stack (target side)

| Layer | Choice (per proposal) | Notes |
| --- | --- | --- |
| Launcher binary | **Rust or Go**, single static ARM64 binary | Sub-15 ms startup goal. Rust preferred by host tooling availability (see below); final choice open. |
| Runtime (game) | **Temurin/OpenJDK 17.0.21.1+2 `aarch64` (glibc)** | Exact build pinned from Phase 0; the depot JRE is `Temurin-17.0.21.1+2`, `java.desktop` etc. included. |
| Windowing / input / audio / GL binding | **LWJGL 3.4.1 `linux-arm64`** natives (`glfw`, `opengl`, `openal`, `stb`, core) | Pinned from Phase 0; depot GLFW is X11-only. |
| Steam API | **`steamworks4j` 1.10.2-FAIR + ARM64 `libsteamworks4j.so` + Valve SDK 1.64 ARM64 `libsteam_api.so`** | Official ARM64 libs exist since SDK 1.63; 1.64 has exact interface parity with the game. Init must succeed (no offline mode). Stub/proxy only for x86-only Steam clients. |
| Graphics driver | Mesa **Freedreno** Gallium OpenGL *or* **Zink over Turnip** | Chosen empirically via `necesse-sim` on Adreno 740/830. |
| Compositor | **Gamescope** inside Armada Game Mode (`gamescope-session-plus@steam.service`) | No nested gamescope; preserve zero-copy `msm` DPU direct scanout; MangoHud `no_display`. |
| Input | Steam Input / **InputPlumber** virtual controllers, read through GLFW | |
| Emulation (fallback + v0.2 proxy) | **FEX-Emu**, Proton/Wine for Windows depots | Fallback target: original `%command%`. |
| JNI shim build | C/C++ toolchain targeting `aarch64` linux | `libsteamworks4j.so` compiled against the pinned `steamworks4j` headers/version and linked to Valve's SDK 1.64 ARM64 `libsteam_api.so`. |
| Probe build | Java + **Gradle wrapper 9.7.1**, packaged under `probes/necesse-sim/` | Uses the game's `steamworks4j-1.10.2-FAIR.jar` (auto-detected) and LWJGL 3.4.1 for both arches. |
| Generic game harness | `bin/run-steam-game.sh` + Just recipes | App-id driven install/status/run/measure; discovers Packr launchers, `jre/bin/java`, or `--command`; sets Steam env and wraps with nativizer. |
| Target harness | Bash: `tools/remote/nativizer-target.sh` + streamed remote scripts (`facts.sh`, `run-sim.sh`, `run-launcher.sh`, `run-game.sh`, `provision-java.sh`) | Deploys/runs/collects over ssh (`TARGET_HOST`, default `frame`; ControlMaster by default); `TARGET_LOCAL=1` runs the same flow in the devcontainer. `provision-java` installs the pinned ARM64 Temurin JRE; `game-run` runs a real depot through `nativizer %command%` semantics. |
| ARM64 JVM on the target | `target.sh provision-java` → Temurin 17.0.21.1+2 aarch64 | Pinned release + SHA-256 in `provision-java.sh`; lands in `~/.local/share/nativizer/runtimes/`; the Steam Frame has no system JVM. |
| ARM native payloads | Versioned bundles under `swapper/payloads/<name>/<version>/linux-<arch>/` (git-ignored), fetched by `bin/fetch-payloads.sh`; the committed `native-overrides/libgdx/...` tree remains a fallback | `swapper/src/payload.rs` resolves/stages them into `<run root>/libs` + `<run root>/patch` (or the legacy `native-overrides/staged/<appid>`), validates the ELF machine, and injects `-Djava.library.path`/`-Dorg.lwjgl.librarypath`/`-cp`. `NATIVIZER_PAYLOAD_DIR` relocates the tree; `NATIVIZER_LIBGDX_LIBS`/`NATIVIZER_LWJGL_LIBS` remain single-bundle overrides. |
| Fake Steamworks JNI (dev) | `steam-stub/build.sh` → `swapper/native-overrides/steam-stub/<arch>` (git-ignored) | `nativizer --steam-stub` / `NATIVIZER_STEAM_STUB` stages `libsteamworks4j.so` (369 no-op exports + startup overrides) and an empty `libsteam_api.so`; no achievements/Workshop/multiplayer. |
| Real Steamworks ARM64 pairs | `steamworks4j-build/build.sh --variant fair-1.10.2\|upstream-1.10.0\|osaris-1.9.0` + pinned upstream clone (shallow, on demand into `artifacts/`) + SDK 1.64 (arm64 and x64) + libgdx jnigen + `osaris-compat.cpp` | FAIR output stays at `native-overrides/steamworks4j/1.10.2/aarch64`; upstream 1.10.0 (351 exports) and Osaris 1.9.0 (364 exports incl. 17 networking natives) land under `payloads/steamworks4j/...`; auto-discovered by `steamworks4j`/profile payload pins. |
| Diagnostics | `drm_info`, `mangoapp`, `perf`, `nm -D`/`objdump -T`, Steam launch logs | Used for scanout, frametimes, hot paths, JNI symbol capture. |

## Development Environment (observed 2026-12-12)

- **The devcontainer is the dev environment.** `.devcontainer/` (image built from `mcr.microsoft.com/devcontainers/base:noble`) is where every build, test and `tools/target` run happens. A shell inside it reports `REMOTE_CONTAINERS=true` and the repo is mounted at `/workspaces/nativizer`.
- **Container toolchain:** Temurin **17** (`javac`/`javap`), Gradle **9.7.1** through the committed wrapper, Rust **1.96.0** with `clippy`/`rustfmt`/`rust-analyzer` and the `aarch64-unknown-linux-gnu` target, **`just` 1.59.0** for the repo `Justfile`, `gcc/g++/binutils-aarch64-linux-gnu`, `qemu-user-static` plus the `/usr/aarch64-linux-gnu` sysroot, `gdb-multiarch`, `rsync`/`openssh-client`/`jq`/`shellcheck`, **`mangohud`** (0.6.9.1, amd64, for real FPS validation of the measurement phase), **`python3` 3.12 + `pip`/`venv`** (throw-away parsing/glue/analysis scripts are encouraged; no need to ask), and X11/GL/ALSA/Pulse/Wayland client libs so `necesse-sim` can open a window and play a tone.
- **Host:** Bazzite 45 (rpm-ostree, x86_64), kernel `7.3.6-ogc4.1.fc45.x86_64`. It only runs the container runtime (podman) and VS Code; **no packages are ever installed on it**. It is neither the ARM64 target nor Armada OS, so on-device validation remains mandatory for graphics/Steamworks/input.
- **Distrobox is retired.** `ubuntu-dev2` (and `fedora-dev`, `nix-devshell`) is no longer used; tools run directly inside the devcontainer. Notes and docs that still mention distrobox are historical, and `tools/remote/nativizer-target.sh` no longer has an `ODIN_BOX`. The container has passwordless **`sudo`** (user `vscode`, Ubuntu 24.04): the user confirmed (2026-12-22) that ad-hoc Ubuntu dev tools (`gdb`, `objdump`, …) may be `sudo apt-get install -y`'d in the running container for an investigation; durable tooling still belongs in `.devcontainer/Dockerfile`.
- **Not in the image:** Steam client / game depots / `libsteam_api.so`, FEX-Emu, Gamescope, Adreno drivers. **Steam is installed on demand** with `bin/install-steam.sh` (i386 arch + `steam-installer`, interactive login, ~700 MB in the container home); `bin/` is on `PATH` (`on-shell-start.sh`, `remoteEnv`). `bin/run-necesse.sh` then installs appid 1169040 through the running client and launches the unmodified depot (~540 MB, container-local library) as the Intel ground truth. Do not add Steam to `.devcontainer/Dockerfile`. The `steamworks4j-1.10.2-FAIR.jar` is copyrighted and git-ignored; copy it into `probes/necesse-sim/libs/` or bind-mount a Steam library and build with `-PnecesseDir=`.
- **`/tmp` is a tmpfs** in the container: LWJGL's `/tmp/lwjgl_<user>/...` extraction is re-created on every launch (fine) and disappears on rebuild/restart.
- **Other:** git repo on `main`, terse lowercase commit subjects.

### Implications

- Everything runs in the container: `./probes/necesse-sim/gradlew -p probes/necesse-sim installDist`, `(cd swapper && cargo test)`, `tools/remote/nativizer-target.sh check`, and `TARGET_LOCAL=1 tools/remote/nativizer-target.sh deploy-run -- ...` (local mode runs in this same container instead of a distrobox).
- ARM64 builds use the container's `aarch64-unknown-linux-gnu` target and `aarch64-linux-gnu-gcc` (pinned in `swapper/.cargo/config.toml`); `qemu-aarch64-static` runs ARM64 smoke tests. FEX-vs-native benchmarks, Gamescope scanout and Steamworks init still require the device.
- JNI shim cross-compilation happens in the container against the pinned headers/SDK, not with ad-hoc host flags.

## Technical Constraints

- **Steam file immutability:** never write inside `steamapps/common/<game>`; Steam "verify integrity" must remain a no-op.
- **No root at launch**; everything under the user's XDG dirs (config in `~/.config`, data in `~/.local/share`, state in `~/.local/state`), system defaults under `/etc/armada`.
- **Latency budgets:** fingerprint < 20 ms; binary startup < 15 ms; watchdog decision window ≈ 10 s.
- **FEX environment pollution:** x86 `LD_PRELOAD` entries (Steam overlay) must be stripped before `exec`ing ARM64 `java`.
- **Version coupling:** runtime, LWJGL natives and `libsteamworks4j.so` must match the exact game-pinned versions; mismatch ⇒ fallback.
- **Steamworks symbol/ABI matching:** the rebuilt ARM64 `libsteamworks4j.so` must expose the JNI symbols the pinned `steamworks4j` expects, and Valve's ARM64 `libsteam_api.so` must export the 14 symbols that JNI imports. SDK 1.64 satisfies the imports and interface versions.
- **Save-path duality:** Proton `compatdata/1169040/pfx/drive_c/users/steamuser/AppData/Roaming/Necesse/` vs. native `~/.config/Necesse/` must never fork into two divergent save trees.

## Dependencies (pinned in Phase 0 — see `doc/plans/target-spec-necesse.md`)

1. **JRE:** Eclipse Temurin `17.0.21.1+2`, JRE image, glibc, HotSpot (depot `jre/release`). Target: same build for `aarch64`.
2. **LWJGL:** `3.4.1` (runtime reports `3.4.1+2`), modules `lwjgl`, `glfw`, `opengl`, `openal`, `stb`; natives `linux/x64` in depot → need `linux/arm64`.
3. **steamworks4j:** `1.10.2-FAIR` (custom build; API has `loadLibraries(SteamLibraryLoader)`, `initEx()`); **369** `Java_*` JNI symbols recorded in `doc/plans/recon/`; the JNI imports only **14** `libsteam_api` symbols.
4. **Valve `libsteam_api.so` (ARM64):** official Steamworks SDK **1.64** `linuxarm64`, SHA-256 `179bfb241de94c0320755b558d91edb0004f72d98bf7ad6f1147f9ada835dcbc`, BuildID `08cecd5b7e0eb610db35bdb7823783903fe3df94`, exact interface parity with the game's x86 lib. The x86 copy bundled in the FAIR jar (`5743903877…`) is historical/for the FEX path.
5. **Game/Steam identity:** AppID `1169040`, Linux depot `1169045`, build `27112537`, game version `1.4.0`.
6. **Armada Steam runtime:** ARM64 Steam client (`bins_sdk_linuxarm64`, `~/.steam/sdkarm64 -> .../Steam/linuxarm64`), FEX + Proton for x86 games. Verify official ARM64 Steamworks init on-device.
7. **Still to capture on-device:** Mesa/Freedreno/Turnip and Gamescope versions on Armada OS; Steam overlay hooks and virtual-controller naming.
8. **Space Haven (LibGDX):** appid `979110`, build `23680735`, Zulu Java 8, LibGDX `1.12.1`, LWJGL `3.3.6-snapshot`, Packr `spacehaven`; Linux ARM64 LibGDX payload in `swapper/native-overrides/libgdx/1.12.1/linux-arm64/`, Steamworks4j `1.10.0` x86-only (ARM pair pending).

## Tool Usage Patterns

- Git: single `main` branch, terse lowercase commit subjects (existing: `initial plan`).
- Tasks: `just` (`Justfile` at the repo root). `just test` is the no-device gate; `just run-n-intel`, `just run-n-swapped` and `just run-n-arm` are the Necesse run recipes; `just games/status-game/install-game/run-game/measure-game/run-syx/measure-syx/run-spacehaven/measure-spacehaven` are the generic app-id recipes. Recipes stay thin — logic lives in `bin/`, `tools/remote/` and `swapper/`.
- No CI yet; Rust formatting/clippy are used manually in `swapper/` (48 unit tests).
- Memory bank + rules in `.clinerules/`; design/plan documents in `doc/plans/`;
  native-vs-FEX results in `doc/benchmarks.md`, produced with the
  `.clinerules/skills/benchmarking/` procedure (`just compare-reports`).
