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
| Probe build | Java + **Gradle wrapper 8.14.3**, packaged under `probes/necesse-sim/` | Uses the game's `steamworks4j-1.10.2-FAIR.jar` (auto-detected) and LWJGL 3.4.1 for both arches. |
| Target harness | Bash: `tools/odin/odin.sh` + streamed remote scripts | Deploys/runs/collects over ssh; `ODIN_LOCAL=1` runs the same flow in `ubuntu-dev2`. |
| Diagnostics | `drm_info`, `mangoapp`, `perf`, `nm -D`/`objdump -T`, Steam launch logs | Used for scanout, frametimes, hot paths, JNI symbol capture. |

## Development Environment (observed 2026-12-12)

- **Host:** Bazzite 45 (`ID=bazzite`, Kinoite/Fedora-based), `x86_64`, kernel `7.3.6-ogc4.1.fc45.x86_64`. **Not** the ARM64 target and **not** Armada OS — on-device testing is mandatory for graphics/Steamworks/input validation.
- **Rust:** `rustc`/`cargo` **1.96.0**, rustup with `x86_64-unknown-linux-gnu` **and `aarch64-unknown-linux-gnu`** installed; `cargo-clippy`, `rustfmt`, `rust-analyzer`, `cargo-miri` present. `swapper/.cargo/config.toml` pins the ARM64 linker.
- **C/C++:** `gcc` 16.2.1 (host only). No clang on the host; `gcc-aarch64-linux-gnu` 13.3.0 is installed in `ubuntu-dev2`.
- **Java ecosystem:** no host JDK/Gradle, but **OpenJDK 17.0.21.1 (`javac`/`javap`) is installed in `ubuntu-dev2`**. The Gradle **wrapper (8.14.3) is committed** in `probes/necesse-sim/`. Distrobox `/tmp` is private; compile into `$HOME`.
- **Go:** not installed.
- **Containers/emulation:** `podman` 6.2.1, `docker` 29.10.1, `distrobox` 1.8.2.5, host `qemu-aarch64` 11.1.3, container `qemu-aarch64-static` (user-mode; can run ARM64 test binaries, not GPU/Steam paths).
- **`ubuntu-dev2` distrobox (Ubuntu 24.04, running):** the fallback when the devcontainer cannot be used; the sanctioned place for ad-hoc deb/apt installs. Invoke as `distrobox enter ubuntu-dev2 -- bash -lc '...'`; cwd and home are shared; passwordless sudo inside. Verified 2026-12-12: gcc 13.3.0, rustc/cargo 1.96, python 3.12.3, **OpenJDK 17.0.21.1**, **gcc-aarch64-linux-gnu 13.3.0**, **qemu-user-static**, rust target `aarch64-unknown-linux-gnu`. Still missing: clang, Go, Gradle on PATH (use the wrapper). Other distroboxes (`fedora-dev`, `nix-devshell`) are exited and unsanctioned. **Host rpm/deb installs are forbidden — see `environment-rules.md`.**
- **Devcontainer (`.devcontainer/`, added 2026-12-12):** based on `mcr.microsoft.com/devcontainers/base:noble`, rewritten from a cloned template. Installs **Temurin 17.0.21.1+2** (`JAVA_HOME` set), **Rust 1.96.0** with `clippy`/`rustfmt`/`rust-analyzer` and the `aarch64-unknown-linux-gnu` target, `gcc/g++/binutils-aarch64-linux-gnu`, `qemu-user-static`, `gdb-multiarch`, `rsync`/`openssh-client`/`jq`/`shellcheck`, and X11/GL/ALSA/Pulse/Wayland client runtime libs so `necesse-sim` can open a window and play a tone. Features: git + GitHub CLI. Host mounts: X11 socket, `/run/user/1000`, dbus, `~/.gitconfig` (copied, not modified), `~/.ssh`; uid 1000 with `--userns=keep-id` (Podman; drop that line for Docker). VS Code extensions: Java (redhat.java, Gradle, java-debug), rust-analyzer, cpptools, TOML, shellcheck, mermaid. Validated by building the image and running `cargo test`/cross-build/qemu, `./gradlew installDist`, and `necesse-sim --headless` and window/GL/audio runs inside it.
- **Other:** Python 3.15.2, git repo on `main` with a single commit.

### Implications

- ARM64 builds use `rustup target add aarch64-unknown-linux-gnu` + `gcc-aarch64-linux-gnu` in `ubuntu-dev2` **or the devcontainer**; the linker is pinned in `swapper/.cargo/config.toml`. `qemu-aarch64-static` runs ARM64 smoke tests; FEX-vs-native benchmarks, Gamescope scanout and Steamworks init still require the device.
- JDK 17 and the Gradle wrapper are in place; `probes/necesse-sim` builds with `./gradlew installDist` in the devcontainer (or `ubuntu-dev2`).
- JNI shim cross-compilation should happen in a controlled aarch64 container, not via ad-hoc host flags.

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

## Tool Usage Patterns

- Git: single `main` branch, terse lowercase commit subjects (existing: `initial plan`).
- No CI, linters, or formatters configured yet; no build tooling committed yet. Rust formatting/clippy available for future `swapper/` work.
- Memory bank + rules in `.clinerules/`; design/plan documents in `doc/plans/`.
