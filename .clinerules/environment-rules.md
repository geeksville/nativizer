# Environment Rules (IMPORTANT — read before running any command)

## Golden rule: work in the devcontainer

The development environment is the repo **devcontainer** (`.devcontainer/`).
A shell inside it shows `REMOTE_CONTAINERS=true` and the repo mounted at
`/workspaces/nativizer`. It carries everything the project needs:

| Tool | Version / purpose |
| --- | --- |
| Temurin JDK | **17** (`javac`, `javap`) for `probes/necesse-sim` |
| Gradle | **9.7.1** via the committed wrapper `probes/necesse-sim/gradlew` |
| Rust | **1.96.0** + `clippy`, `rustfmt`, `rust-analyzer`, target `aarch64-unknown-linux-gnu` |
| `just` | **1.59.0** (pinned upstream musl release, verified against `SHA256SUMS`) runs the repo `Justfile` |
| aarch64 cross toolchain | `aarch64-linux-gnu-gcc` / `g++` / binutils (`nm -D` for JNI export diffs) |
| qemu | `qemu-aarch64-static` plus the `/usr/aarch64-linux-gnu` sysroot |
| harness | `ssh`, `rsync`, `jq`, `shellcheck`, `ripgrep`, `file`, `gdb-multiarch` |
| `mangohud` | 0.6.9.1 (amd64) for real FPS validation; nativizer preloads `libMangoHud_dlsym.so:libMangoHud.so` |
| `python3` | 3.12 with `pip`/`venv`; use it freely for throw-away parsing/glue/analysis scripts (no need to ask) |
| GUI/audio | X11/GL/ALSA/Pulse/Wayland **client** libs, so `necesse-sim` can open a window and play a tone |

Run builds and tests directly in the container — **do not prefix commands with
`distrobox enter ...` any more**:

```bash
./probes/necesse-sim/gradlew -p probes/necesse-sim installDist
(cd swapper && cargo fmt --check && cargo clippy --all-targets && cargo test)
tools/remote/nativizer-target.sh check                 # TARGET_LOCAL=1 runs it right here
```

`tools/remote/nativizer-target.sh` drives the nativizer flows on a target over ssh
(wrapping the generic SSH harness in the armada-tools repo,
`tools/device/target/target.sh`): `TARGET_HOST` (default `odin3`; set
`TARGET_HOST=frame TARGET_USER=steamos` for the Steam Frame), `TARGET_USER`,
`TARGET_TIMEOUT`, `TARGET_LOCAL=1` for the container, legacy `ODIN_*` aliases. The
harness is located via `ARMADA_TOOLS_DIR`, `./armada-tools` or `../armada-tools`.
The general skills live in armada-tools (`.clinerules/skills/`); this repo keeps
the benchmarking `compare.py` copy and a pointer in `.clinerules/skills/README.md`.

Container-local installs: prefer editing `.devcontainer/Dockerfile` and
rebuilding. A throw-away `sudo apt-get install` inside the running container is
acceptable while experimenting, but anything a build or test depends on must be
baked into the Dockerfile (and mirrored in `doc/plans/build-and-test.md`).

**`sudo` works inside the running container (2026-12-22).** The user confirmed
we are back to developing from the devcontainer (`REMOTE_CONTAINERS=true`,
Ubuntu 24.04, user `vscode` with passwordless sudo) and that local Ubuntu dev
tools may be installed directly here (`sudo apt-get install -y gdb objdump …`)
instead of reaching for a distrobox or asking the host. Install what an
investigation needs; still prefer baking durable tooling into
`.devcontainer/Dockerfile`.

## Throw-away scripts: python3 is fair game

`python3` **3.12** (with `pip` and `venv`) is in the image for exactly the
kind of quick one-off parsing/glue/analysis scripts you might otherwise fight
with `awk`/`jq`. Write them anywhere under `/tmp` and run them directly — no
need to ask first. Ubuntu noble marks the system Python as externally managed
(PEP 668), so install third-party packages into a venv
(`python3 -m venv /tmp/venv && /tmp/venv/bin/pip install ...`) rather than
`pip3 install --system`.

## Distrobox is deprecated

`ubuntu-dev2` — and every other distrobox (`fedora-dev`, `nix-devshell`) — is
**retired** for this project. Do not run `distrobox enter ubuntu-dev2 -- ...`,
do not add distrobox steps to scripts or docs, and do not reintroduce
no device-specific (`ODIN_BOX`-era) helpers. Older notes that mention it are historical; the
commands themselves work unchanged inside the devcontainer (just drop the
prefix).

## The host is off-limits for package installs

The developer's main machine is **Bazzite 45 / rpm-ostree (Fedora-based)** and
effectively read-only for package management:

- **Cline MUST NOT install rpms or debs on the host** (`dnf`, `rpm -i`, `apt`, `dpkg`, `pip --system`, etc.).
- Do not ask the user to install host packages either.
- The host only needs to run the container runtime (podman) and VS Code; all toolchain work happens in the devcontainer.

## If something is missing or broken in the container

Fix the container instead of falling back to a distrobox: add the package to
`.devcontainer/Dockerfile` and rebuild (`Dev Containers: Rebuild Container`),
or start it with the `devcontainer` CLI. If the container runtime itself is
down, stop and tell the human — there is no sanctioned host/distrobox
workaround any more.

## Steam on Intel (on demand)

The image intentionally has **no Steam client**. Installing it needs an
interactive login (Steam Guard), ~200 MB of 32-bit libraries and a ~500 MB
client self-update, and most builds/tests do not need it. Do **not** bake it
into `.devcontainer/Dockerfile`.

When real Steamworks/Steam-games testing on Intel is useful:

```bash
install-steam.sh     # idempotent; adds i386, installs steam-installer, links `steam`
steam                # first run downloads the client; log in once
```

`bin/` is on `PATH` in the container. The client lives in the container home,
so a rebuild requires re-running the script and logging in again. Never install
Steam on the host.

## What still cannot be validated off-device

FEX-Emu, the ARM64 Steam client / `steamclient.so`, Gamescope direct scanout,
Adreno Freedreno/Turnip rendering, Steam Input/InputPlumber naming and real
frame times/wattage require the ARM64 device (Odin 3 / Retroid Pocket 6,
Armada OS). qemu only proves that a binary runs.

## No distrobox — disassembly/analysis happens in this container (updated 2026-12-22)

The 2026-12-21 exception that allowed the user's `ubuntu-dev2` distrobox for
ad-hoc disassembly is **superseded**: this session runs from the repo
devcontainer again (`REMOTE_CONTAINERS=true`, Ubuntu 24.04, passwordless
`sudo`), so do analysis here — it already has `gdb`, `objdump` (binutils) and
`python3`, and anything else can be installed with `sudo apt-get install -y …`
in the running container. Do **not** `distrobox enter ubuntu-dev2` (the binary
is not even present in this container) and do not add distrobox steps to
scripts or docs. Project builds still live in `.devcontainer/`, Armada package
builds on the target, and the pinned `ubuntu:22.04` / `machlator-linux-cross`
containers for Vela/Machlator. Do not `docker kill` containers blindly:
`docker ps` on the host also sees unrelated containers.
