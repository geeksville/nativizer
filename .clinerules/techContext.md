# Tech Context

## Intended Technology Stack (target side)

| Layer | Choice (per proposal) | Notes |
| --- | --- | --- |
| Launcher binary | **Rust or Go**, single static ARM64 binary | Sub-15 ms startup goal. Rust preferred by host tooling availability (see below); final choice open. |
| Runtime (game) | **OpenJDK 17 `aarch64`** | Must match the bundled JRE major version found in Phase 0. |
| Windowing / input / audio / GL binding | **LWJGL 3.3.x `linux-arm64`** natives (`glfw`, `opengl`, `openal`, `stb`, …) | Exact patch + module list pinned from Phase 0. |
| Steam API | **`steamworks4j` + ARM64 `libsteamworks4j.so`** | v0.1 linked against an open-source local stub; v0.2 bridges to Valve's x86_64 `libsteam_api.so` via an out-of-process proxy. |
| Graphics driver | Mesa **Freedreno** Gallium OpenGL *or* **Zink over Turnip** | Chosen empirically via `necesse-probe` on Adreno 740/830. |
| Compositor | **Gamescope** inside Armada Game Mode (`gamescope-session-plus@steam.service`) | No nested gamescope; preserve zero-copy `msm` DPU direct scanout; MangoHud `no_display`. |
| Input | Steam Input / **InputPlumber** virtual controllers, read through GLFW | |
| Emulation (fallback + v0.2 proxy) | **FEX-Emu**, Proton/Wine for Windows depots | Fallback target: original `%command%`. |
| JNI shim build | C/C++ toolchain targeting `aarch64` linux | `libsteamworks4j.so` compiled against the pinned `steamworks4j` headers/version. |
| Probe build | Java + **Gradle** (`build.gradle`), packaged under `probes/necesse-probe/` | Optional native `libsteam_api.so` stub built with the C toolchain. |
| Diagnostics | `drm_info`, `mangoapp`, `perf`, `nm -D`/`objdump -T`, Steam launch logs | Used for scanout, frametimes, hot paths, JNI symbol capture. |

## Development Environment (observed 2026-12-12)

- **Host:** Bazzite 45 (`ID=bazzite`, Kinoite/Fedora-based), `x86_64`, kernel `7.3.6-ogc4.1.fc45.x86_64`. **Not** the ARM64 target and **not** Armada OS — on-device testing is mandatory for graphics/Steamworks/input validation.
- **Rust:** `rustc`/`cargo` **1.96.0**, rustup with **only `x86_64-unknown-linux-gnu`** installed; `cargo-clippy`, `rustfmt`, `rust-analyzer`, `cargo-miri` present.
- **C/C++:** `gcc` 16.2.1 (host only). **No clang, no `aarch64-linux-gnu-gcc`, no zig, no `cargo-zigbuild`.**
- **Java ecosystem:** **no `java`, `javac`, or `gradle`** — must be installed (or run in a container) before the probe can be built.
- **Go:** not installed.
- **Containers/emulation:** `podman` 6.2.1, `docker` 29.10.1, `distrobox` 1.8.2.5, `qemu-aarch64` 11.1.3 (user-mode; can run ARM64 test binaries, not GPU/Steam paths).
- **`ubuntu-dev2` distrobox (Ubuntu 24.04, running):** the sanctioned place for **all deb/apt installs** and Linux dev toolchains — JDK 17, clang, `aarch64-linux-gnu-gcc`, etc. Invoke as `distrobox enter ubuntu-dev2 -- bash -lc '...'`; cwd and home are shared; passwordless sudo inside. Verified 2026-12-12: gcc 13.3.0, rustc/cargo 1.96, python 3.12.3; JDK 17 available via apt; no Java/Gradle/clang/cross-gcc/Go installed yet. Other distroboxes (`fedora-dev`, `nix-devshell`) are exited and unsanctioned. **Host rpm/deb installs are forbidden — see `environment-rules.md`.**
- **Other:** Python 3.15.2, git repo on `main` with a single commit.

### Implications

- ARM64 builds require either `rustup target add aarch64-unknown-linux-gnu` + an `aarch64-linux-gnu-gcc` linker (container/distrobox is the low-friction route; podman/docker/distrobox already available), or building on-device.
- The probe's Gradle/JDK 17 setup is currently missing on the host; install JDK 17 **inside the `ubuntu-dev2` distrobox** (`environment-rules.md`) and pin Gradle with a committed wrapper — the distrobox apt Gradle is 4.4.1, too old.
- JNI shim cross-compilation should happen in a controlled aarch64 container, not via ad-hoc host flags.
- `qemu-aarch64` can smoke-test CLI/fingerprinter logic, but FEX-vs-native benchmarks, Gamescope scanout, and Steamworks init can only be validated on Odin 3 / Retroid Pocket 6.

## Technical Constraints

- **Steam file immutability:** never write inside `steamapps/common/<game>`; Steam "verify integrity" must remain a no-op.
- **No root at launch**; everything under the user's XDG dirs (config in `~/.config`, data in `~/.local/share`, state in `~/.local/state`), system defaults under `/etc/armada`.
- **Latency budgets:** fingerprint < 20 ms; binary startup < 15 ms; watchdog decision window ≈ 10 s.
- **FEX environment pollution:** x86 `LD_PRELOAD` entries (Steam overlay) must be stripped before `exec`ing ARM64 `java`.
- **Version coupling:** runtime, LWJGL natives and `libsteamworks4j.so` must match the exact game-pinned versions; mismatch ⇒ fallback.
- **Steamworks symbol/ABI matching:** ARM64 shim must expose the JNI symbols the pinned `steamworks4j` expects.
- **Save-path duality:** Proton `compatdata/1169040/pfx/drive_c/users/steamuser/AppData/Roaming/Necesse/` vs. native `~/.config/Necesse/` must never fork into two divergent save trees.

## Dependencies (to be pinned in Phase 0)

1. Bundled JRE version → target OpenJDK 17 aarch64 build.
2. Exact LWJGL 3.3.x patch version + native module set.
3. Exact `steamworks4j` version + JNI symbol table.
4. Valve `libsteam_api.so` version on the depot (for the v0.2 proxy).
5. Mesa/Freedreno/Turnip versions shipped by Armada OS; Gamescope version.
6. Steam client/Steam Input behavior on Armada (overlay hooks, virtual controller naming).

## Tool Usage Patterns

- Git: single `main` branch, terse lowercase commit subjects (existing: `initial plan`).
- No CI, linters, or formatters configured yet; no build tooling committed yet. Rust formatting/clippy available for future `swapper/` work.
- Memory bank + rules in `.clinerules/`; design/plan documents in `doc/plans/`.
