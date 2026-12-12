# nativizer devcontainer

One container with everything needed to build and test both halves of the
project off-device:

| Piece | Why |
| --- | --- |
| **Temurin 17 JDK** | `probes/necesse-sim` build/run (matches the game's JVM line) |
| **Gradle 9.7.1** | committed wrapper in `probes/necesse-sim/`, warmed by `post-create.sh` |
| **`just` 1.59** | runs the repo `Justfile` (`just test`, `just run-n-intel`, ...) |
| **Rust 1.96** (`cargo`, `clippy`, `rustfmt`, `rust-analyzer`) | the `swapper/` launcher |
| **`aarch64-unknown-linux-gnu` target + `gcc/g++/binutils-aarch64-linux-gnu`** | cross-builds `swapper/`; `aarch64-linux-gnu-nm -D` diffs JNI exports |
| **`qemu-user-static`** | runs the aarch64 launcher without the device |
| **`rsync`, `openssh-client`, `jq`** | `tools/odin` deploy/run/collect over SSH |
| **X11/GL/ALSA + Wayland client libs** | lets `necesse-sim` open a window / play a tone when the host session is mounted |
| **`shellcheck`, `ripgrep`, `file`, `gdb-multiarch`** | linting and ELF/core inspection |

Python/poetry, Siril, Chrome, Homebrew, flatpak, Jekyll and the Docker CLI from
the template this was cloned from are intentionally gone; nothing in this repo
uses them.

## First build

The repo `Justfile` wraps the common tasks (`just --list` shows them):

```bash
just test             # PII guard, fmt/clippy/unit tests, sim build + headless run
just build-sim        # ./gradlew installDist
just build-launcher   # x86_64 release binary
just build-launcher-arm && ODIN_LOCAL=1 just run-n-arm   # ARM64 + qemu smoke
```

The underlying commands, if you prefer them directly:

```bash
./probes/necesse-sim/gradlew -p probes/necesse-sim installDist
(cd swapper && cargo fmt --check && cargo clippy --all-targets && cargo test)
(cd swapper && cargo build --release --target aarch64-unknown-linux-gnu)
qemu-aarch64-static -L /usr/aarch64-linux-gnu \
  swapper/target/aarch64-unknown-linux-gnu/release/nativizer version
```

`installDist` needs the game's `steamworks4j-1.10.2-FAIR.jar`. Either copy it
into `probes/necesse-sim/libs/` or bind-mount the host Steam library and pass
`NECESSE_DIR=` (see the commented mount in `devcontainer.json`). The upstream
1.10.0 fallback in `build.gradle` lacks the FAIR API, so the build fails
without the real jar.

## Device testing

`tools/odin/odin.sh check|deploy|run|collect` work unchanged from inside the
container as long as the host `~/.ssh` is mounted (it is) and the host SSH
agent is shared via `SSH_AUTH_SOCK`. `build` and `ODIN_LOCAL=1` now run
directly in this container instead of shelling out to a distrobox, so
`ODIN_LOCAL=1 tools/odin/odin.sh deploy-run -- --headless --no-steam`
exercises the whole loop here without touching the host.

## Steam on demand

Steam is deliberately **not** part of the image: it needs an interactive login
(Steam Guard), pulls ~200 MB of 32-bit libraries and then self-updates another
~500 MB into the container home. Most builds and sim runs do not need it.

To exercise the real Steamworks path on Intel:

```bash
install-steam.sh   # idempotent: adds i386, installs steam-installer, links `steam`
steam              # first run downloads the client; log in once
```

Then, still with a logged-in client:

```bash
run-necesse.sh --status      # depot install state, buildid, display, axis
run-necesse.sh --timeout 90  # install appid 1169040 on demand and launch it
```

`run-necesse.sh` (also in `bin/`) asks the running client to install the game if
the depot is missing, then launches the depot's own JVM with the launch
environment captured in the Target Spec. `verdict=PASS` means the game reached
an authenticated Steamworks client — the Intel baseline for the ARM64 swap.

`install-steam.sh` lives in `bin/`, which is on `PATH` in the container
(`on-shell-start.sh` for interactive shells, `remoteEnv` for VS Code
terminals). Client state lives in the container home, so a rebuild means
re-running the script and logging in again.

## Host assumptions

* Linux x86_64 host, user uid/gid **1000**, Podman (or Docker with the
  `--userns=keep-id` line removed).
* `~/.gitconfig` and `~/.ssh` exist (they are bind-mounted).
* For GUI/audio runs the host session must expose `/tmp/.X11-unix`,
  `/run/user/1000` and `DISPLAY`/`XAUTHORITY`; this is what `containerEnv` and
  `mounts` already pass through.

## Not in the image (by design)

* The Steam client / game depots are not baked in; `install-steam.sh` (in `bin/`,
  see above) installs Steam on demand. FEX-Emu, Gamescope and Adreno GPU drivers
  are validated on the ARM64 device (`doc/plans/build-and-test.md` section 9).
* The copyrighted game depot / FAIR jar.
