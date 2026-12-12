# Environment Rules (IMPORTANT — read before running any command)

## Golden rule

This project is developed inside a **devcontainer** (`.devcontainer/`), which
carries the JDK, Rust, aarch64 cross toolchain, qemu and the SSH harness tools.
Cline still sometimes runs on the developer's main machine, which is
**Bazzite 45 / rpm-ostree (Fedora-based)** and effectively read-only for
package management:

- **Cline MUST NOT install rpms or debs on the host** (`dnf`, `rpm -i`, `apt`, `dpkg`, `pip --system`, etc. are forbidden outside containers).
- Do not ask the user to install host packages either — use the devcontainer, or the distrobox below.
- If a task cannot run in the devcontainer (e.g. the container runtime is down), use the `ubuntu-dev2` distrobox.

## Use the `ubuntu-dev2` distrobox when the devcontainer is unavailable

`ubuntu-dev2` is a running distrobox (`quay.io/toolbx/ubuntu-toolbox:24.04`, Ubuntu 24.04). It shares the home directory, preserves the current working directory, and has passwordless sudo for installs **inside the container only**.

```bash
# invoke a command non-interactively
distrobox enter ubuntu-dev2 -- pwd

# run a shell payload (preferred for multi-step work: one entry, one startup cost)
distrobox enter ubuntu-dev2 -- bash -lc 'command1; command2'

# install debs inside the container — never on the host
distrobox enter ubuntu-dev2 -- sudo apt-get update
distrobox enter ubuntu-dev2 -- sudo apt-get install -y openjdk-17-jdk-headless
```

Examples of what belongs inside `ubuntu-dev2`:

- **JDK 17 / `javac` / Java builds** (`openjdk-17-jdk-headless` = 17.0.19 on 24.04) — needed for `probes/necesse-sim`.
- **Clang / aarch64 cross toolchains** (`gcc-aarch64-linux-gnu`, `clang`) for `libsteamworks4j.so` / JNI shim cross-compilation.
- Any other `apt`-only dependency of the build or test tooling.

## Verified state of `ubuntu-dev2` (2026-12-12)

| Tool | Status |
| --- | --- |
| `apt-get` + `sudo -n` | ✅ works non-interactively |
| `gcc` | ✅ 13.3.0 |
| `rustc` / `cargo` | ✅ 1.96.0 (shared `~/.cargo`, same as host) |
| `python3` | ✅ 3.12.3 |
| `java` / `javac` | ✅ OpenJDK **17.0.21.1** (`openjdk-17-jdk-headless`) |
| Gradle | ❌ on PATH — use the committed **wrapper 8.14.3** in `probes/necesse-sim/` |
| `gcc-aarch64-linux-gnu` | ✅ 13.3.0 (ARM64 cross-linker) |
| `rustup target` | ✅ `x86_64-unknown-linux-gnu`, `aarch64-unknown-linux-gnu` (shared `~/.rustup`) |
| `qemu-user-static` | ✅ `qemu-aarch64-static` for ARM64 smoke tests |
| `clang`, `go` | ❌ not installed — install via apt if needed |

Other distroboxes exist but are **not** the sanctioned dev environment: `fedora-dev` (exited), `nix-devshell` (exited).

## What this means in practice

- **Host (outside the distrobox): use only what is already installed** — `rustc`/`cargo` 1.96 (only the `x86_64-unknown-linux-gnu` target), host `gcc` 16.2.1, `git`, `python3`, `qemu-aarch64`, `podman`/`docker`, `distrobox`. No installs, ever.
- **Anything Java/Gradle/JNI/cross-compilation → wrap in `distrobox enter ubuntu-dev2 -- ...`.**
- Prefer single `bash -lc '...'` payloads (each `distrobox enter` has ~1 s startup overhead); put the canonical invocation in repo scripts/README rather than hard-coding host-only paths.
- The home directory is shared, so files created/edited inside the container are the same files in the repo — no copying needed.
- When the devcontainer arrives, prefer it for all toolchain work; this distrobox rule remains the fallback until then.
- Things that need host kernel/GPU/Steam (FEX-Emu, Gamescope, `drm_info`, Steam Input, Steamworks init) cannot be validated here at all — those require on-device testing on Armada OS (Odin 3 / Retroid Pocket 6).
