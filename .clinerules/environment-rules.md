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
tools/target/target.sh check                 # TARGET_LOCAL=1 runs it right here
```

`tools/target` drives any target over ssh: `TARGET_HOST` (default `frame`,
i.e. `ssh steamos@frame`), `TARGET_USER`, `TARGET_TIMEOUT`, `TARGET_LOCAL=1`
for the container, legacy `ODIN_*` aliases. The first connection to the Frame
takes ~15 s (wifi); the default `ControlMaster` keeps later calls instant.

Container-local installs: prefer editing `.devcontainer/Dockerfile` and
rebuilding. A throw-away `sudo apt-get install` inside the running container is
acceptable while experimenting, but anything a build or test depends on must be
baked into the Dockerfile (and mirrored in `doc/plans/build-and-test.md`).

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

## User's distrobox for ad-hoc disassembly (user-authorized 2026-12-21)

The user explicitly offered their local Ubuntu distrobox for ad-hoc commands
and **binary disassembly** (e.g. objdump/gdb on game EXEs/PEs) — it has the
same `/home` (and `/tmp`) mounted. The container is named `ubuntu-dev2` in
`distrobox list` (the user calls it "distrobox-dev2"; `distrobox enter
ubuntu-dev2 -- bash -c '...'`). It has binutils (`objdump`), gdb, python3-pip
and can install extra tooling inside itself if needed. This is an exception
for analysis work only — the project toolchain/builds still live in the repo
`.devcontainer` (and Armada package builds on the target, and the pinned
`ubuntu:22.04` docker/podman containers for Vela/Machlator). Do not `docker
kill` containers blindly: `docker ps` on the host also sees the distrobox
containers (`ubuntu-dev2` etc.).
