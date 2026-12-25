# Plan: `armada-tools` — a shareable ARM64 / Armada development toolbox

**Date:** 2026-12-25
**Status:** **Implemented (Phases 0–7).** The repo is published at
<https://github.com/geeksville/armada-tools> (`main`), currently still checked out in
the git-ignored nested `nativizer/armada-tools/` directory (move it out to its own
checkout when convenient and drop `/armada-tools/` from nativizer `.gitignore`).
Decisions and deviations are recorded in §11.1.
**Audience:** Kevin (owner) + coding agents; eventually other Armada OS / ARM64 handheld
developers.
**Inputs:** this repo as of `a2a9ede` (`nativizer`), its submodules `armada`, `armor`,
`mac-experiment/machlator`, the embedded clone `assets/vela`, and the `.clinerules/skills/`
skill set.

---

## 0. Why

`nativizer` was created as a focused experiment: swap a Java game's x86 runtime (JRE +
LWJGL + Steamworks JNI) for native ARM64 equivalents, with a watchdog and automatic FEX
fallback. That work still lives in `swapper/`, `probes/`, `steam-stub/` and
`steamworks4j-build/` and is small.

Most of the repo has since become a **playground for ARM64/Armada research on the AYN Odin 3**:

- **Armor** — an x86-64/i386 → AArch64 translator (`armor/` submodule), benchmarked against FEX.
- **Vela** — NPU upscaling / FSR 4 (`assets/vela`, an embedded clone with our PR branches).
- **Machlator** — macOS arm64 games on ARM64 Linux (`mac-experiment/machlator` submodule),
  with our exported upstream patches.
- **Turnip / Mesa / GPU driver experiments** (`turnip-ai/`, `tools/mesa-*`).
- **FEX / Wine / Proton crash debugging** (`tools/fex-*`, `tools/wine-*`,
  `tools/eden-*`, `doc/plans/eden-fex-crash.md`).
- **Profiling & benchmarking** — generic Steam-game capture (`tools/perf_capture*.py`),
  Factorio CLI benchmarks (`tools/factorio_bench.py`), MangoHud/Gamescope/DPU analysis.
- **Device operations** — btrfs SD-card automount (`tools/armada-btrfs.sh`),
  backup/restore (`tools/odin3-backup/`), X11 helpers, core-dump symbolization.
- **Reusable AI skills** (`.clinerules/skills/*`) and a large body of research
  documentation (`doc/plans/`, `doc/reports/`, `doc/bug-reports/`).

Only a minority of that tree is nativizer. The general tooling and the knowledge in the
skills are useful to other people working on ARM64 handhelds, and they are useful to us
from future projects without dragging along nativizer's Java/Steamworks baggage (a
`--privileged` devcontainer, Gradle, Java, X11/audio mounts, Steam).

**This plan splits it out into a new GPL-3.0 project, `armada-tools`:**

1. A new git repo (`geeksville/armada-tools`) whose content is mostly *moved* out of this
   repo, bootstrapped in a subdirectory here (`nativizer/armada-tools/`) so it can be
   built and tested before it becomes a standalone checkout and GitHub repo.
2. A **low-permission devcontainer** that other people can actually run.
3. All general tools/scripts/skills/agent rules/docs moved there, with paths updated.
4. Basic documentation for humans and AI agents.
5. **`projects/` clones managed by an installer instead of git submodules** — the four
   repos above (plus optional reference repos) are cloned by `install.py` into
   `projects/<name>`, and VS Code is configured to see each as its own git repo.

`nativizer` remains the home of the runtime-swap experiment (and the Steam Frame
bring-up), loses the submodules and the moved directories, and gets a pointer to
`armada-tools` for the rest. Nothing in `armada-tools` changes behaviour: this is a
packaging, layout, documentation and dev-environment refactor.

---

## 1. Goals and non-goals

**Goals**

- A clean, shareable GPL-3.0 repo with a clear README and a devcontainer that works for a
  stranger with Docker or Podman and VS Code (no `--privileged`, no host PID/IPC, no
  seccomp overrides, no host UID mapping hacks).
- Every general script/tool/skill/doc has exactly one home (the new repo) and its path
  references are correct.
- `projects/` clones replace all four embedded repos; an idempotent installer recreates
  the working layout on a fresh clone.
- Human docs (`docs/`) and AI docs (`AGENTS.md`, `.clinerules/`, skills) are consistent,
  cross-linked, and describe the real current state (not the 200 KB session log).
- `nativizer` still passes `just test` and keeps its own devcontainer and docs.

**Non-goals**

- No functional changes to the moved tools (behaviour-preserving refactor; path and
  `projects/` resolution are the only edits).
- No upstream PR churn; existing patch series and PR branches stay as they are.
- Do not port nativizer itself into `armada-tools`.
- Do not commit third-party binaries, game files, Valve SDK binaries, or cloned repos.
- Do not delete the research history from `nativizer` (the nativizer repo keeps its own
  git history and its remaining docs).

---

## 2. Repo identity, license, boundaries

| Item | Proposed value | Notes |
| --- | --- | --- |
| Name | `armada-tools` | See Q1 |
| Remote | `https://github.com/geeksville/armada-tools` | Public, see Q1 |
| License | **GPL-3.0** (copy `nativizer/LICENSE`, update copyright line) | Armor is GPL-3.0-only, Vela is GPL-3.0, Armada is GPL; Machlator is MIT but our patches are our own work. No incompatible code is copied. |
| Language/tooling | Bash + Python 3 stdlib + Markdown + Rust/C/C++ only inside cloned projects | Same conventions as today: Python scripts stdlib-only, `shellcheck --severity=warning`, `just` task runner. |
| PII | Same privacy rules as nativizer (`.clinerules/privacy-rules.md`) + `tools/check-no-pii.sh` | Never capture Steam account IDs/SteamID64/etc. |
| Secrets/assets | `projects/` and `artifacts/` are git-ignored; no vendor binaries in git | A cloned repo is never vendored; patches are plain text. |
| Provenance | Each moved doc keeps its content; a short note in README says it was moved from the `nativizer` repo (with original paths in the commit message / Q2 history decision) | See Q2. |

---

## 3. Proposed `armada-tools` layout

```text
armada-tools/
├── README.md                    # what/why, quick start, safety, repo map
├── LICENSE                      # GPL-3.0
├── AGENTS.md                    # canonical instructions for AI agents (also human conventions)
├── CLAUDE.md -> AGENTS.md       # optional symlink for Claude Code (see Q9)
├── CONTRIBUTING.md              # short: style, tests, PII, device-test rules
├── Justfile                     # `just test`, `just projects`, device/build shortcuts
├── install.py                   # clones/updates projects/ from projects.json (stdlib only)
├── projects.json                # manifest: which repos, fork/upstream, branch, kind
├── projects/                    # git-ignored clones; projects/.gitignore keeps the folder
├── artifacts/                   # git-ignored run/build outputs; artifacts/.gitignore
├── .devcontainer/
│   ├── Dockerfile               # minimal shared toolchain (see §6)
│   ├── devcontainer.json        # low-permission defaults
│   ├── post-create.sh           # dynamic repo root, gh credential helper, toolchain report
│   └── README.md                # what's in the image, opt-in capabilities
├── .vscode/
│   ├── settings.json            # git.repositoryScanMaxDepth, excludes for projects/artifacts
│   └── extensions.json          # recommended extensions
├── .clinerules/                 # Cline rules; .kilo -> .clinerules symlink (as today)
│   ├── rules.md                 # pointer to AGENTS.md + repo-specific rules
│   ├── environment-rules.md     # container/device rules (generalised)
│   ├── privacy-rules.md         # moved from nativizer
│   └── skills/                  # the 7 skills (canonical location; see Q9)
├── tools/
│   ├── device/                  # Odin3/Armada device operations
│   │   ├── armada-btrfs.sh
│   │   ├── backup/              # odin3_backup.py + odin3-backup.sh + README
│   │   ├── core-dump-map.py
│   │   ├── core-notes-analysis.py
│   │   ├── redact-fex-capture.py
│   │   ├── run-under-pty.py
│   │   └── xfocus.py xgrab.py xinput.py xshot.py
│   ├── build/                   # cross-builds + on-device container builds
│   │   ├── armor-build.sh
│   │   ├── armada-proton-build.sh
│   │   ├── fex-rebuild.sh
│   │   ├── fex-trace-instrument.py
│   │   ├── mesa-*.sh / mesa-*.py
│   │   ├── wine-patch-build.sh
│   │   ├── wine-rebuild.sh
│   │   └── wine-segv-teb-guard.py
│   ├── capture/                 # perf_capture.py + perf_capture_remote.py
│   ├── bench/                   # factorio_bench.py
│   ├── investigations/eden/     # eden-* crash-capture scripts (evidence for eden-fex-crash.md)
│   ├── check-no-pii.sh          # copied from nativizer (nativizer keeps its copy)
│   └── scratch/                 # one-off investigation scripts + README index (as today)
├── workstreams/
│   ├── machlator/               # from mac-experiment/: PLAN.md, README.md, patches/, recon/, tools/
│   │   └── plans/factorio-fix.md
│   └── turnip-ai/               # from turnip-ai/: PLAN.md, README.md, benchmarks.md, recon/, scripts/
├── docs/
│   ├── getting-started.md
│   ├── devcontainer.md
│   ├── devices.md               # SSH/Tailscale to a handheld, power profile, safety
│   ├── projects.md              # what each project is, branches, build entry points
│   ├── tools.md                 # one-line index of every tool + owning skill
│   ├── workflows.md             # perf capture, benchmarks, crash triage, container builds
│   ├── safety.md                # device-mutating commands (format, sudo, root phases)
│   ├── benchmarks.md            # Class B (Armor compute) + Class C (Factorio) results
│   ├── troubleshooting.md
│   ├── plans/                   # research plans moved from doc/plans/ (see §4.3)
│   ├── reports/                 # moved from doc/reports/
│   └── bug-reports/             # moved from doc/bug-reports/
└── .gitattributes
```

`tools/target/` **stays in nativizer** (its commands are hard-wired to `necesse-sim`,
the launcher and Java provisioning — see Q10). The new repo's device tools use plain
`ssh`/`scp` with a `~/.ssh/config` host alias (documented in `docs/devices.md`).

---

## 4. What moves, what stays

### 4.1 Top-level

| Today in `nativizer` | Goes to `armada-tools` | Notes |
| --- | --- | --- |
| `tools/` (most files) | `tools/` (grouped, see §4.2) | `tools/target/` and a copy of `tools/check-no-pii.sh` stay in nativizer |
| `.clinerules/skills/` (all 7) | `.clinerules/skills/` | Updated for `projects/` + new tool paths; nativizer keeps pointers |
| `.clinerules/environment-rules.md` | generalised copy | nativizer keeps its own (Steam/Java/X11-specific) version |
| `.clinerules/privacy-rules.md` | copy | Both repos need it; keep identical text |
| `.clinerules/{memory-bank,activeContext,progress,…}.md` | no (fresh compact bank, see Q8) | Old log stays in nativizer |
| `mac-experiment/` | `workstreams/machlator/` (PLAN, README, patches, recon, tools) | `mac-experiment/machlator/` submodule → `projects/machlator` |
| `turnip-ai/` | `workstreams/turnip-ai/` | `gungnir/` clone stays git-ignored; move `scripts/`, `recon/`, plans |
| `assets/vela` (embedded clone) | `projects/vela` (cloned by `install.py`) | Local branches must be pushed/verified first (§8 Phase 0) |
| `armada/` submodule | `projects/armada` | |
| `armor/` submodule | `projects/armor` | 1.4 GB with build outputs; fresh clone is much smaller |
| `factorio-fix.md` (repo root) | `workstreams/machlator/plans/factorio-fix.md` | Machlator Factorio plan |
| `doc/reports/*` | `docs/reports/*` | All general (see §4.3) |
| `doc/bug-reports/*` | `docs/bug-reports/*` | All general (see §4.3) |
| `doc/turnip-ai.md` | `docs/plans/turnip-ai.md` (or drop; duplicates `turnip-ai/README.md`) | Tiny prompt note |
| `doc/benchmarks.md` | split: Class B/C → `docs/benchmarks.md`; Class A stays | Cross-link both files |
| `.clinerules/skills/benchmarking/scripts/{compare.py,fetch-report.sh}` | moves with the skill | Nativizer's `just compare-reports` switches to a local copy (§8 Phase 5) |

### 4.2 `tools/` mapping

| Today | New path | Owning skill |
| --- | --- | --- |
| `tools/armada-btrfs.sh` | `tools/device/armada-btrfs.sh` | (device ops; `docs/devices.md`) |
| `tools/odin3-backup/` | `tools/device/backup/` | (device ops; add to `docs/devices.md`) |
| `tools/xfocus.py`, `xgrab.py`, `xinput.py`, `xshot.py` | `tools/device/` | (device ops) |
| `tools/core-dump-map.py`, `core-notes-analysis.py` | `tools/device/` | `debug-stacked-runtimes` |
| `tools/run-under-pty.py`, `redact-fex-capture.py` | `tools/device/` | `debug-stacked-runtimes` |
| `tools/armor-build.sh` | `tools/build/armor-build.sh` | `armor-translator` |
| `tools/armada-proton-build.sh` | `tools/build/armada-proton-build.sh` | `target-container-build` |
| `tools/fex-rebuild.sh`, `fex-trace-instrument.py` | `tools/build/` | `target-container-build`, `debug-stacked-runtimes` |
| `tools/mesa-*.sh`, `tools/mesa-*.py` | `tools/build/` | `target-container-build` |
| `tools/wine-patch-build.sh`, `wine-rebuild.sh`, `wine-segv-teb-guard.py` | `tools/build/` | `target-container-build`, `debug-stacked-runtimes` |
| `tools/perf_capture.py`, `perf_capture_remote.py` | `tools/capture/` | `perf-capture` |
| `tools/factorio_bench.py` | `tools/bench/factorio_bench.py` | `benchmarking` |
| `tools/eden-*.sh`, `eden-core-gdb.sh` | `tools/investigations/eden/` | evidence for `docs/plans/eden-fex-crash.md` |
| `tools/scratch/` (58 entries + README) | `tools/scratch/` | `tools/scratch/README.md` moves too; drop `__pycache__` |
| `tools/check-no-pii.sh` | `tools/check-no-pii.sh` (copy; nativizer keeps its copy) | used by both Justfiles |
| `tools/target/` | **stays in nativizer** | nativizer-specific flows (Q10) |

While moving, each script gets only these changes:

- `REPO_ROOT` / project lookup: `projects/<name>` (with `PROJECTS_DIR` override), instead
  of `armor/`, `mac-experiment/machlator/`, `assets/vela`.
- `artifacts/` paths stay relative to the new repo root (`artifacts/...`).
- Default device host stays `odin3` where it is already the default (`odin3-backup`,
  `build-machlator.sh --install` to `MAC_HOST`); override env vars stay.
- Skill/doc path references are updated in the same change.

### 4.3 Documentation split (`doc/plans/`)

**Moves to `armada-tools/docs/plans/`:**

| File | Subject |
| --- | --- |
| `armor.md`, `armor-benchmark.md`, `armor-optim.md` | Armor translator build/benchmark/optimization |
| `eden-fex-crash.md` | FEX/Wine/Eden Crafters crash investigation |
| `enshrouded-optim.md` | Vela/Enshrouded FSR4 + NPU tuning |
| `gamescope-coalesce-mangoapp.md`, `h2-overlay-bandwidth-fixes.md`, `mangohud-overhead.md` | Gamescope/MangoHud/DPU overlay work |
| `lens-island-perf.md`, `lens-optim.md` | Len's Island Turnip/Machlator optimization (L1–L5) |
| `machlator-presentation-fixes.md`, `post-nativizer.md` | Machlator presentation + steamos-ingress plan |
| `odin3-gpu-bottleneck-plan.md` | Odin3 GPU bottleneck investigation |
| `zero-company-optim.md` | Zero Company FEX/UE5 investigation |

**Moves to `armada-tools/docs/reports/`:** all 9 files (`btrfs.md`,
`gamescope-pr-writeup.md`, `h2-overlay-bandwidth.md`, `odin3-armor-factorio.md`,
`odin3-stage3-pipeline-audit.md`, `odin3-valheim-mangohud.md`, `pr-hybrid.md`,
`pr-lens-l2.md`, `pr-valheim.md`).

**Moves to `armada-tools/docs/bug-reports/`:** everything, including the
`mesa-freedreno-submit-bo-table-uaf/` evidence directory.

**Stays in `nativizer/doc/`:** `user-guide.md`, `plans/{idea,measure,steamframe,
steamworks4j,steamworks-arm64-recon,target-spec-necesse,target-eden-crafters,
target-next-java,target-stardew,target-terrateria,future-targets,pin-version,
build-and-test}.md`, `plans/recon/`, and `doc/benchmarks.md` (Class A only).
`build-and-test.md` describes the nativizer devcontainer; the new repo writes its own
`docs/devcontainer.md` instead of splitting that file.

### 4.4 What stays in `nativizer` (after the split)

`swapper/`, `probes/`, `steam-stub/`, `steamworks4j-build/`, `bin/`, `tools/target/`,
`tools/check-no-pii.sh`, `doc/user-guide.md`, the nativizer plans/recon above, its own
`.devcontainer/`, its `.clinerules/` (memory bank + trimmed environment rules + a
pointer/remaining copies), and a trimmed `Justfile`. The three submodules and the
`assets/vela` embedded repo are removed from the tree and `.gitmodules` (their history
stays in nativizer's git log; the working copies live on as `armada-tools/projects/*`).

---

## 5. `projects/` — a clone installer instead of submodules

### 5.1 Manifest (`projects.json`)

A simple JSON document (stdlib-readable; no YAML dependency), declared as data so any
tool or doc can read it:

```json
{
  "schema": 1,
  "projects": {
    "armada": {
      "kind": "fork",
      "fork": "https://github.com/geeksville/armada.git",
      "upstream": "https://github.com/armada-os/armada.git",
      "branch": "a8xx-hybrid-autotune",
      "notes": "Armada OS packages/image; device builds via packages/build-local.sh"
    },
    "armor": {
      "kind": "fork",
      "fork": "https://github.com/geeksville/armor.git",
      "upstream": "https://github.com/turnipos/armor.git",
      "branch": "odin3-benchmarks",
      "notes": "translator; Rust 1.99.1 via rust-toolchain.toml; build with tools/build/armor-build.sh"
    },
    "machlator": {
      "kind": "fork",
      "fork": "https://github.com/geeksville/Machlator.git",
      "upstream": "https://github.com/K1rAQu/Machlator.git",
      "branch": "pr-factorio",
      "notes": "macOS arm64 games; build via workstreams/machlator/tools/build-machlator.sh"
    },
    "vela": {
      "kind": "fork",
      "fork": "https://github.com/geeksville/vela.git",
      "upstream": "https://github.com/zrprod9-cmyk/vela.git",
      "branch": "pr-vela-vk-handback",
      "notes": "NPU upscaling/FSR4; PR branches pr-enshrouded, pr-vela-fgeable, pr-vela-vk-handback"
    },
    "gamescope": {
      "kind": "upstream",
      "upstream": "https://github.com/OpenGamingCollective/gamescope.git",
      "notes": "reference only; patches in workstreams/ + docs/plans"
    },
    "mangohud": {
      "kind": "upstream",
      "upstream": "https://github.com/flightlessmango/MangoHud.git",
      "notes": "reference only"
    },
    "mesa": {
      "kind": "upstream",
      "upstream": "https://gitlab.freedesktop.org/mesa/mesa.git",
      "depth": 1,
      "notes": "reference only; huge, opt-in via --only mesa"
    }
  }
}
```

- `kind: fork` → `origin` = our fork (so `git push` goes there), `upstream` = the upstream
  repo. `kind: upstream` → `origin` = upstream only.
- Branch conventions follow today's skills: work on a branch, push WIP/PR branches to
  `origin`, PR against `upstream`, never commit to a detached HEAD.
- `depth: 1` / optional `--filter=blob:none` for large reference repos.
- Per-project commits are not pinned by the installer; documented pins live in the
  relevant skill/doc (e.g. Machlator base, Armor pin) and can be added as an optional
  `"ref"` field later.

### 5.2 Installer (`install.py`, stdlib only)

```text
./install.py                 # clone/refresh every project in projects.json
./install.py --list          # show manifest + clone status
./install.py --only armada,armor
./install.py --update        # fetch + fast-forward the configured branch where clean
./install.py --ssh           # use git@github.com: URLs (needs an SSH key/agent)
./install.py --dry-run
./install.py --workspace     # write armada-tools.code-workspace with cloned projects
```

Behaviour:

- Clone into `projects/<name>` (`PROJECTS_DIR` overrides the location). Idempotent: an
  existing directory is reported and never deleted or reset; `--update` only
  fast-forwards a clean checkout, otherwise it prints what it skipped.
- After cloning a fork project, set `origin` = fork and `upstream` = upstream (also
  normalising `vela`, whose current checkout has `origin`=upstream and `fork`=our fork).
- Checkout the manifest `branch` if it exists on `origin`; otherwise stay on the default
  branch and say so.
- Never touches `artifacts/`; creates `projects/` and `artifacts/` on first run.
- `projects/.gitignore` (`*`) and `artifacts/.gitignore` (`*`) make both folders show up
  in Explorer while keeping the parent repo clean.

### 5.3 VS Code awareness

- `.gitignore` ignores `projects/` and `artifacts/`.
- `.vscode/settings.json`:
  - `"git.repositoryScanMaxDepth": 3` — VS Code's default scan depth is 1 and
    `projects/<name>` is two levels down; verify in Phase 3 that each clone appears as
    its own repository in Source Control,
  - `"git.autoRepositoryDetection": true`,
  - `"files.watcherExclude"` / `"search.exclude"` / `"files.exclude"` entries for
    `projects/**`, `artifacts/**`, and build directories inside projects, so watching a
    2 GB clone does not bog the editor down.
- Each clone appears in Source Control as its own repository; the parent ignores it.
- Optional `--workspace` writes a multi-root `.code-workspace` (root + each clone) for
  people who want one Explorer tree with per-project roots; it is git-ignored and
  regenerated by the installer. Default recommendation: single root + nested repos (Q7).

### 5.4 Scripts find projects through one env var

Every tool that needs a project resolves `PROJECTS_DIR` (default `<repo>/projects`) and
then `$PROJECTS_DIR/<name>`; no tool hard-codes `armor/` or `mac-experiment/machlator/`
any more. This is a small edit in `tools/build/armor-build.sh`,
`workstreams/machlator/tools/build-machlator.sh`, `.../build-vela-fsr4.sh`, and the
skills that mention those paths.

---

## 6. Devcontainer: shareable and low-permission

### 6.1 What the new container needs

Driven by the moved tools/skills, not by nativizer:

| Need | Image / config | Why |
| --- | --- | --- |
| `git`, `openssh-client`, `rsync`, `jq`, `file`, `ripgrep`, `less`, `unzip`, `curl`, `wget`, `gnupg`, `shellcheck`, `python3` (+`pip`/`venv`), `build-essential`, `pkg-config` | apt | tools, parsing, scripts |
| `just` (pinned upstream musl release, as today) | pinned tarball + checksum | repo `Justfile` |
| `clang`, `llvm`, `lld`, `binutils`, `gdb-multiarch`, `radare2` | apt | Armor ARM64EC object + PE import checks, ELF/AArch64 core symbolization, reverse-engineering skill |
| `rustup`: default **1.99.1**, `rustfmt`/`clippy`/`rust-analyzer`, targets `aarch64-unknown-linux-musl`, `aarch64-pc-windows-msvc`, `arm64ec-pc-windows-msvc` | rustup | `tools/build/armor-build.sh` (Armor pins 1.99.1 in `rust-toolchain.toml`; rustup can auto-install per-repo toolchains, preinstalling avoids the first-armor-build download) |
| Python `capstone` (optional apt/pip) | apt/pip | Mach-O disassembly helpers (`mac-on-arm-linux` skill) |
| GitHub CLI | devcontainer feature `github-cli` | `gh auth git-credential` in post-create, PR creation by the human |
| Git | devcontainer feature `git:1` | recent git |

**Not in the image (all nativizer-specific):** Temurin JDK/Gradle, `mangohud`, GL/X11/
Wayland/ALSA/Pulse client libs, `qemu-user-static`, `gcc-aarch64-linux-gnu` (Armor uses
`rust-lld` + `clang`), `radare2`-heavy nativizer bits, Java extensions. If a future skill
needs one, add it with a comment in the Dockerfile and `docs/devcontainer.md`.

### 6.2 Default permissions (the important part)

The current nativizer devcontainer uses `--privileged`, `--network=host`, `--ipc=host`,
`--security-opt seccomp=unconfined`, `--security-opt label=disable`, `--userns=keep-id`
and nine host mounts (X11, `/run/user/1000`, dbus, ssh, gitconfig, …). That is far too
much for a shared project. Proposed footprint:

| Setting | Proposal | Why |
| --- | --- | --- |
| `runArgs` | **none required** by default | works on Docker Desktop, Linux Docker and rootless Podman |
| `--userns=keep-id` | **removed** | Podman-only flag; breaks Docker users. Document as a Podman troubleshooting tip in `docs/devcontainer.md`. |
| `--privileged` | **removed** | only needed for rootless-podman-in-container; documented opt-in for container builds (§6.3) |
| `--ipc=host`, seccomp/label overrides | **removed** | only nativizer's GL/Steam work needed them |
| X11/Wayland/audio/dbus/`/etc/localtime` mounts | **removed** | tools talk to the device over SSH; the container never renders |
| `--network=host` | **recommended keep** (Q6) | needed so `ssh odin3` resolves via the host's Tailscale MagicDNS (`systemd-resolved` stub is unreachable from a bridged container); it is a network-namespace share, not a privilege escalation. Document how to drop it (LAN IP / `--add-host`). |
| SSH | mount **`SSH_AUTH_SOCK`** into the container + read-only `~/.ssh/config` and `~/.ssh/known_hosts`; set `ControlPath`/`ControlMaster` to a container path (`$HOME/.ssh-ctl/%r@%h:%p`) | no writing into host `~/.ssh`, no private-key-permission problems; `git` over HTTPS uses `gh` |
| Git identity | do **not** bind-mount host `~/.gitconfig`; post-create only configures the `gh` credential helper; README tells users to set `user.name`/`user.email` (or use the host mount as an opt-in snippet) | avoids writing/copying host config and leaking host identity paths |
| Extensions (optional) | `timonwong.shellcheck`, `rust-lang.rust-analyzer`, `ms-vscode.cpptools`, `tamasfe.even-better-toml`, `bierner.markdown-mermaid`, `saoudrizwan.claude-dev` | devcontainer `customizations.vscode.extensions`; Java/Gradle extensions dropped |

`post-create.sh` must be path-independent (compute `REPO_ROOT` from `$0`, not
`/workspaces/nativizer`), create `projects/` + `artifacts/`, configure the gh credential
helper, and print the toolchain versions. It must not warm Gradle or reference missing
vendor jars.

### 6.3 Optional capabilities (documented, not default)

`docs/devcontainer.md` describes copy-paste snippets for:

- **Container builds** (Machlator `build-machlator.sh`, Vela's `arm64ec/build.sh`,
  optionally Armor/Proton): either mount the host Docker/Podman socket
  (`"source=/var/run/docker.sock,target=/var/run/docker.sock,type=bind"` or the
  `docker-outside-of-docker` feature) or run rootless Podman inside (`--privileged`,
  `--userns=keep-id`). Without this, the moved build scripts fail with a clear
  "docker/podman not found" — they already accept `DOCKER=` / document the requirement.
- **Host network off** for people using LAN IPs: `TARGET_HOST=user@192.168.x.y`.
- **Podman on Linux**: the `--userns=keep-id:uid=1000,gid=1000` line.

### 6.4 Validation limit inside this devcontainer

This container has no `docker`/`podman`/`devcontainer` CLI or socket, so the new
`.devcontainer/` cannot be built here; Phase 4 validates the *contents* (shellcheck,
`bash -n`, JSON parse, and running `just test` here using the same tool set) and the
image itself is validated by the owner with `Dev Containers: Rebuild Container` on a
checkout of `armada-tools` (checklist in `docs/devcontainer.md` / Phase 4 gate).

---

## 7. Documentation for humans and AI

### 7.1 Human docs

| File | Content |
| --- | --- |
| `README.md` | One-paragraph what/why; safety note (some tools format/backup/change a handheld); 5-line quick start (clone → open devcontainer → `./install.py` → read `docs/getting-started.md`); repo map; project table; link to skills/benchmarks; license |
| `docs/getting-started.md` | Prerequisites, clone, devcontainer (or plain Linux with the same packages), `./install.py`, first read-only commands, where logs/artifacts go |
| `docs/devcontainer.md` | What is in the image; permission footprint and why; opt-in capabilities (Docker socket, host network off, Podman); rebuild checklist |
| `docs/devices.md` | Connecting to an Armada handheld (`ssh`/Tailscale, `HOST`/`TARGET_HOST` aliases), power profile, `/run` vs `$HOME`, never install packages on the device, backup/restore (`tools/device/backup/README.md`), btrfs SD card tool |
| `docs/projects.md` | Table: project → purpose → remotes/branch → build entry point → skill; how to add a project to `projects.json` |
| `docs/tools.md` | One-line index of every script (path, purpose, device/docker/network needs, owning skill/doc) |
| `docs/workflows.md` | The four common loops: perf capture, benchmarking (Class B/C), crash triage (stacked runtimes), on-device container build; each links the skill |
| `docs/safety.md` | Which tools mutate a device (format btrfs, sudo writes to `/etc`, restart services, reboot), how to back up first, what is read-only |
| `docs/benchmarks.md` | Class B (Armor vs FEX compute) and Class C (Factorio) records + method pointer; links to nativizer's Class A |
| `docs/troubleshooting.md` | SSH/Tailscale in container, docker socket, PII guard hits, "wrong host", `pkill -f` self-match, etc. |
| `docs/plans/`, `docs/reports/`, `docs/bug-reports/` | Moved research record (the long-form evidence behind the skills) |
| `CONTRIBUTING.md` | Style (shellcheck, stdlib Python), `just test`, commit/push rules, never commit secrets/binaries, AI-agent conventions pointer |

### 7.2 AI docs

- **`AGENTS.md` (repo root, canonical)**:
  - purpose and hard rules: privacy/PII, no package installs on host/devices, do not push/
    open PRs without asking (mirroring the Armada/Machlator `AGENTS.md` rules already in
    use), commit style, `projects/` conventions;
  - "read the relevant skill first" index (the 7 skills + when to use each);
  - how tools should be written (resolve `PROJECTS_DIR`, stdlib Python, `shellcheck`,
    artifacts under `artifacts/`, device tools safe by default);
  - how to add a tool/skill/project.
- **`.clinerules/`** for Cline (kept, as today) + **`.kilo -> .clinerules`** symlink:
  - `rules.md` (short pointer to `AGENTS.md` + repo-specific notes),
  - `environment-rules.md` (devcontainer-is-the-environment rule, `sudo apt-get` allowed
    in the container for an investigation, device is read-only-ish, Podman/Docker),
  - `privacy-rules.md` (moved from nativizer),
  - `skills/` — the 7 skills moved here, texts updated for `projects/`, `tools/...`
    paths, and the new repo name (the skill format stays plain Markdown so other agents
    can read them; `AGENTS.md` points at `.clinerules/skills/`).
- Optional `CLAUDE.md -> AGENTS.md` symlink for Claude Code (Q9).
- **Memory bank**: a fresh, compact one (`projectbrief.md`, `activeContext.md` with one
  short "current focus" per project/workstream, `progress.md` per workstream) — not the
  210 KB nativizer session log. The detailed knowledge is already in the skills and the
  moved plans (Q8).

### 7.3 Writing rules for moved docs

- Keep the research content verbatim; only fix paths (`projects/`, `tools/...`) and add
  a one-line "moved from nativizer `<old path>`" header where helpful.
- Every skill/doc path reference is validated by a `rg` sweep in Phase 2/5 (search for
  `mac-experiment/`, `assets/vela`, `tools/odin3-backup`, `tools/perf_capture`,
  `armor-build.sh`, `git submodule`, `.clinerules/skills`).

---

## 8. Migration plan

### Phase 0 — Decisions and pre-flight (nothing moves)

1. Answer the questions in §11 (or accept the recommended defaults).
2. **Push every local-only or unverified branch** in the repos about to be re-cloned, so
   nothing is lost when the old checkouts are deleted. Inventory as of this plan:
   - `assets/vela`: `pr-enshrouded`, `pr-vela-fgeable`, `pr-dxgi-spoof-arm64ec` track
     `fork/*`; `pr-vela-vk-handback` currently tracks `origin/main` — verify it is pushed
     to `geeksville/vela` (older notes say it was), then `-u fork/pr-vela-vk-handback`.
   - `armada`: `a8xx-hybrid-autotune` (pushed); `backup/h2-overlay-bandwidth-with-preset2`
     is local-only → push to fork or explicitly drop.
   - `armor`: `odin3` is local-only (no upstream) → push to `geeksville/armor:odin3`;
     `odin3-benchmarks` is pushed.
   - `mac-experiment/machlator`: `pr-8fps`, `pr-factorio`, `pr-lens-l2`, `pr-lensisland1`,
     `pr-speedups`, `pr-valheim` track `origin/*`; local-only `pr-77`, `pr-presentation`,
     `pr-zomboid`, `upstream-pr77`, `backup/*` → decide which to push (e.g.
     `pr-presentation`) and which are archival.
3. Record the current commit pins (armor `7692bdbd`, armada `09e6fa15`, etc.) in the
   relevant skills/docs and in the Phase 1 commit message.
4. Confirm the new devcontainer tool list (§6.1) and permission footprint (§6.2).

*Gate:* every branch we care about exists on a remote; the Q1–Q12 answers are recorded in
this plan.

### Phase 1 — Bootstrap the new repo in a subdirectory

- Create `nativizer/armada-tools/` and add `/armada-tools/` to `nativizer/.gitignore`
  (temporary; removed when the repo is split out in Phase 7).
- `git init` there (a separate repo nested in a directory the parent ignores), `LICENSE`
  (GPL-3.0 from nativizer), `README.md` skeleton, `CONTRIBUTING.md`, `.gitattributes`,
  `.gitignore` (`projects/`, `artifacts/`, build dirs, caches), `projects/.gitignore` +
  `artifacts/.gitignore`, `.vscode/settings.json` (`git.repositoryScanMaxDepth: 3`,
  excludes), `.vscode/extensions.json`.
- First commit: `initial: armada-tools skeleton (moved from nativizer)`.
- No history migration unless Q2 says yes; if yes, build the repo with `git filter-repo`
  from a mirror clone of nativizer restricted to the moved paths, then add the new files
  on top.

*Gate:* `git status` is clean in both repos; the nested repo is ignored by nativizer
(`git -C ../.. status --short` shows nothing for `armada-tools/`).

### Phase 2 — Move tools, skills, docs, workstreams

Copy (or filter-repo) files per §4.1–§4.3 into `armada-tools/`:

1. `tools/*` → `tools/{device,build,capture,bench,investigations}/` + `tools/scratch/` +
   `tools/check-no-pii.sh` (drop `__pycache__`).
2. `.clinerules/skills/*` → `armada-tools/.clinerules/skills/`; `privacy-rules.md`;
   generalised `environment-rules.md`.
3. `mac-experiment/{PLAN.md,README.md,patches,recon,tools}` →
   `workstreams/machlator/`; `factorio-fix.md` → `workstreams/machlator/plans/`.
4. `turnip-ai/{PLAN.md,README.md,benchmarks.md,recon,scripts}` →
   `workstreams/turnip-ai/` (skip `gungnir/`, `out/`).
5. Docs from §4.3 → `docs/plans/`, `docs/reports/`, `docs/bug-reports/`; split
   `doc/benchmarks.md` into Class B/C (`docs/benchmarks.md`) and Class A (nativizer).
6. Write the new human docs (`README.md`, `docs/*.md`) and `AGENTS.md` + `.clinerules/`
   rules/memory bank.

Edit paths in the moved files: `PROJECTS_DIR`/`projects/` lookups, `tools/...` paths in
skills and docs, `mac-experiment` → `workstreams/machlator`, repo name in README/skill
intros. Then sweep:

```bash
rg -n 'mac-experiment/|assets/vela|tools/odin3-backup|tools/perf_capture|tools/factorio_bench|submodule' armada-tools
```

*Gate:* sweep shows only intentional mentions (e.g. "moved from …"); `shellcheck` and
`python3 -m ast` pass on the moved files; `python3 -m json.tool projects.json` OK.

### Phase 3 — `projects/` installer and retarget build scripts

1. Write `projects.json` and `install.py` (stdlib), plus `Justfile` recipes
   (`projects`, `projects-install`, `test`).
2. Test the installer in a temp dir first (`PROJECTS_DIR=/tmp/ptest ./install.py
   --dry-run`, then a real run), then for real into `projects/`.
3. Retarget the build scripts to `$PROJECTS_DIR/<name>`:
   `tools/build/armor-build.sh` (armor), `workstreams/machlator/tools/build-machlator.sh`
   and `build-vela-fsr4.sh` (machlator/vela), `docs/projects.md` build pointers.
4. Verify VS Code nested-repo detection (`.vscode/settings.json` scan depth) with at
   least one clone.

*Gate:* fresh `install.py` run creates `projects/{armada,armor,machlator,vela}` with the
right remotes/branches; re-running is a no-op; `--dry-run` changes nothing.

### Phase 4 — Devcontainer rewrite

- Write `.devcontainer/{Dockerfile,devcontainer.json,post-create.sh,README.md}` per §6.
- Static validation here: `bash -n`, `shellcheck`, JSON parse (`python3 -m json.tool` works
  on JSONC only after comment strip — use a small parse check), and run the repo
  `just test` in the *current* container (tooling superset; note any missing package that
  must be added to the new Dockerfile).
- Owner gate: open a checkout of `armada-tools` on the host, `Dev Containers: Rebuild
  Container`, then run the checklist in `docs/devcontainer.md` (`just test`,
  `./install.py --list`, `git` in a project, `ssh odin3 true`, one device read-only
  command).

*Gate:* image builds on Docker **and** rootless Podman; no `--privileged`; SSH via agent
works; VS Code shows each clone as a repo.

### Phase 5 — Trim `nativizer`

- Delete the moved files/dirs; remove the three submodules (`git rm` the gitlinks +
  remove `.git/modules` entries) and drop them from `.gitmodules`; remove `assets/vela`
  (embedded repo) and the now-empty `assets/`.
- Trim `Justfile`: remove moved files from the `test` lint/ast lists; drop
  `compare-reports` or point it at a local copy of `compare.py`; keep all nativizer
  recipes (`target-*`, `run-n-*`, `measure-*`, `build-*`).
- Keep `.clinerules/` for nativizer (memory bank, its own environment rules, privacy
  rules, `tools/check-no-pii.sh`); replace the moved skills with a pointer:
  "general ARM/device skills and tooling live in `armada-tools`".
- Update `README.md`, `doc/plans/build-and-test.md`, `doc/benchmarks.md` and the memory
  bank to remove references to moved paths and state that `armada-tools` is the home of
  the general tooling. Keep `tools/target/` (Q10).
- Remove `/armada-tools/` from `.gitignore` at Phase 7 (not here — the subdir still
  exists during testing).

*Gate:* `just test` in nativizer passes; `git grep` for moved names finds only intentional
pointers.

### Phase 6 — End-to-end validation from `armada-tools`

Smoke matrix (read-only unless noted), documented as a checklist in the PR/commit or
`docs/devcontainer.md`:

| Check | Command |
| --- | --- |
| Unit/static | `just test` (shellcheck, python AST, PII guard, `projects.json` check, `install.py --dry-run`) |
| Installer | `./install.py --list`; `./install.py --only armor` in a scratch `PROJECTS_DIR` |
| Device, read-only | `tools/device/backup/odin3_backup.py status --verify`; `python3 tools/capture/perf_capture.py status`; `tools/device/armada-btrfs.sh --dry-run` |
| Device, mutating | only if needed, with the user's device idle: one controlled run and restore |
| Cross-build | `tools/build/armor-build.sh --no-wow64`? (full run is ~minutes; gate = artifacts in `artifacts/armor-build/<sha>/`) |
| Machlator/Vela container builds | requires Docker/Podman (skipped here; document as "needs §6.3 opt-in") |
| Docs | path sweep clean; `docs/tools.md` lists every script |

*Gate:* the static + read-only checks pass; heavy/device-mutating checks are either run
with the owner or recorded as manual gates.

### Phase 7 — Split out and publish

- Move `nativizer/armada-tools/` to its own checkout location, remove the temporary
  `/armada-tools/` ignore entry from nativizer.
- `gh repo create geeksville/armada-tools --public` (or create in the browser), push
  `main`, verify the rendered README and license.
- Update nativizer's README and memory bank with the final URL.
- Optional: open a short announcement/discussion, add `docs/` links from the nativizer
  README.

*Gate:* fresh clone of `armada-tools` on a clean machine: open devcontainer, run
`./install.py`, `just test`, read `docs/getting-started.md` — no dead ends.

---

## 9. Validation and CI

`just test` in `armada-tools` (mirrors the nativizer gate, minus Java/Rust builds):

1. `tools/check-no-pii.sh` over staged + worktree.
2. `shellcheck --severity=warning` on every `tools/**/*.sh`, `workstreams/**/*.sh`,
   `.clinerules/skills/*/scripts/*.sh`, `.devcontainer/post-create.sh`,
   `tools/device/armada-btrfs.sh` and its embedded mounter (extracted as nativizer does).
3. `python3 -c 'import ast…'` over every `*.py` (tools, skills, devcontainer helpers).
4. `python3 -m json.tool projects.json` + `./install.py --dry-run` and `--list` (no
   network needed for `--dry-run`).
5. Optional: a tiny docs link/path check (`rg` for known stale prefixes returning nothing).

GitHub Actions (optional, cheap, no device): the same `just test` on `ubuntu-latest`
(shellcheck/python present; no Docker needed because `install.py --dry-run` does not
clone). Device and container-build checks are **manual gates** — they need the handheld
and a container runtime.

---

## 10. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| A local-only branch in a submodule/embedded clone is lost when the old checkout is deleted | Phase 0 pushes/records every branch (§8 Phase 0 inventory); keep the old directories until the new `projects/` clones verify (`git branch -a` check) |
| Moved scripts break because of hard-coded `armor/`, `mac-experiment/`, `assets/vela`, `REPO_ROOT` assumptions | `PROJECTS_DIR` convention + full path sweep + Phase 6 smoke matrix |
| Skills/docs (thousands of path references, e.g. 28 in skills alone) go stale | Phase 2 sweep `rg`; nativizer keeps pointers; use the doc-writing rule §7.3 |
| New devcontainer fails for others (no `/var/run/docker.sock`, no X11, Podman vs Docker, missing ssh agent) | Minimal default (`runArgs` none except optional host network), opt-ins documented in `docs/devcontainer.md`, tests on Docker + rootless Podman |
| VS Code does not show nested repos | `git.repositoryScanMaxDepth` + `git.autoRepositoryDetection`; verify with a clone in Phase 3 |
| Moving a 1.4 GB `armor/` or 2.1 GB `mac-experiment/` working tree bloats the new repo | Nothing large is copied: clones live in git-ignored `projects/`; only text/scripts/docs move; `artifacts/` ignored |
| Losing git history that documents research | Q2: default fresh history but nativizer keeps the original history; docs retain content and dates |
| Licensing/PII of moved patches and docs | GPL-3.0 project; patches are our own text; `check-no-pii.sh` gate; no third-party binaries |
| Splitting while both repos are actively used (Odin3 work continues) | Do the split as a short sequence (Phases 1–5 in one working session); tools keep working via the new paths; nativizer cleanup is last |
| `tools/target` still in nativizer duplicates device SSH plumbing | Accepted for now (Q10); the new repo uses plain ssh/`~/.ssh/config`; revisit if another project needs the harness |

---

## 11. Questions for the owner

Defaults are what the plan assumes if you don't say otherwise.

1. **Repo name/owner/visibility.** `geeksville/armada-tools`, public, GPL-3.0 — OK? Any
   other name you prefer? *(default: as above)*
   ok
2. **Git history for moved files.** Fresh history in `armada-tools` (clean shareable
   repo; original history stays in `nativizer`) vs. `git filter-repo` so `git log --follow`
   works for moved tools/docs? *(default: fresh history; filter-repo optional)*
3. **Bootstrap location.** `nativizer/armada-tools/` (temporary git-ignored nested repo,
   moved out in Phase 7) — as proposed — or a sibling `/workspaces/armada-tools` right
   away? *(default: nested subdir)*
4. **Which projects in `projects.json`.** Just the four we work on (`armada`, `armor`,
   `vela`, `machlator`) or also reference-only clones (`gamescope`, `mangohud`, `mesa`)?
   *(default: all seven; `mesa` opt-in via `--only`)*
   all of those 
5. **Nativizer's remaining share.** Should the `benchmarking` skill and the Class A
   protocol live only in `armada-tools` (nativizer links to it), or does nativizer keep
   its own copy for its A/B work? *(default: move the skill; nativizer keeps a short
   pointer + a local `compare.py` copy for `just compare-reports`)*
6. **Devcontainer permissions.** Minimal with only `--network=host` + SSH agent socket
   (recommended; makes `ssh odin3`/Tailscale MagicDNS work), fully minimal (no `runArgs`
   at all; users set `HOST=user@ip`), or include a Docker socket by default (needed for
   Machlator/Vela container builds)? *(default: `--network=host` + agent, Docker
   documented opt-in; everything else removed)*
7. **VS Code workspace shape.** Single root with `projects/*` as nested repos in Source
   Control, or a generated multi-root `.code-workspace`? *(default: single root + nested;
   implement `--workspace` as an option)*
8. **Memory bank / session log.** Fresh compact memory bank in `armada-tools` (the 210 KB
   `activeContext.md` etc. stay in nativizer), or migrate the research log into
   `armada-tools/docs/archive/`? *(default: fresh compact; old log stays)*
9. **Agent entry points.** `AGENTS.md` canonical + `.clinerules/` + `.kilo` symlink;
   also add `CLAUDE.md -> AGENTS.md` and/or `.github/copilot-instructions.md`? *(default:
   AGENTS.md + .clinerules + .kilo + CLAUDE.md symlink)*
   is there somethinm besides .kilo/.clinerules that would work truly cross agent with stuff like copilot/claude/etc?  some std convention.
10. **`tools/target/`.** Keep it in nativizer (its commands are tied to `necesse-sim`/
    launcher/Java), or generalise it and move it to `armada-tools/tools/device/target/`
    with nativizer depending on a copy? *(default: keep in nativizer; armada-tools uses
    plain ssh)*
    move to armada-tools and generalize
11. **One-off `tools/scratch/`.** Move it with the tooling (keeping its README index) or
    leave/prune it? *(default: move as-is minus `__pycache__`)*
12. **`tools/check-no-pii.sh` and `privacy-rules.md`.** Copies in both repos (default) or
    a single home? *(default: identical copies in both; easy and tiny)*


### 11.1 Decision log (2026-12-25, as implemented)

| Q | Decision |
| --- | --- |
| 1 | **Yes:** `geeksville/armada-tools`, public, GPL-3.0. |
| 2 | Default: **fresh history** in the new repo (the moved files' history stays in nativizer's log). |
| 3 | Default: bootstrapped as nested, git-ignored **`nativizer/armada-tools/`**; **published** as `geeksville/armada-tools` (2026-12-25, `gh repo create … --push`); moving the nested checkout out is left to the owner. |
| 4 | **All seven projects** in `projects.json` (armada, armor, machlator, vela, gamescope, mangohud, mesa). `./install.py` clones all but `mesa` by default (`auto: false`); `--all` or `--only mesa` includes it. |
| 5 | Default: benchmarking skill moved; nativizer keeps a pointer (`.clinerules/skills/README.md`) plus a local copy of `compare.py`/`fetch-report.sh` for `just compare-reports`. |
| 6 | Default: **`--network=host`** only in `runArgs`; `~/.ssh` mounted **read-only** (simpler than the agent socket for keys; the agent-mount alternative is documented in `docs/devcontainer.md`). Everything else removed (`--privileged`, IPC, seccomp, userns, X11/audio/dbus). Docker/Podman for container builds is opt-in and documented. |
| 7 | Default: single root; nested clones appear in Source Control via `git.repositoryScanMaxDepth: 3`; `./install.py --workspace` writes an optional multi-root workspace. |
| 8 | Default: fresh compact memory bank (`.clinerules/{projectbrief,activeContext}.md`); the old session log stays here. |
| 9 | **Cross-agent convention:** `AGENTS.md` is canonical (the agents.md standard — read by Codex/Cursor/Gemini/…); `CLAUDE.md` → `AGENTS.md` (Claude Code), `.github/copilot-instructions.md` → `../AGENTS.md` (GitHub Copilot), `.clinerules/` + `.kilo` → `.clinerules` (Cline/Kilo), skills stay plain Markdown under `.clinerules/skills/`. |
| 10 | **Moved and generalised** (overrides the earlier default): the generic harness is now `armada-tools/tools/device/target/target.sh` (`check`, `provision-java`, `push`, `pull`, `script`, `exec`, `shell`, `logs`; default `TARGET_HOST=odin3`, ControlMaster socket under `/tmp`). Nativizer keeps its device flows in `tools/remote/nativizer-target.sh` (+ `run-sim.sh`, `run-launcher.sh`, `run-game.sh`), which calls the armada-tools harness (`ARMADA_TOOLS_DIR`, `./armada-tools` or `../armada-tools`); `just target-*` recipes unchanged in name. |
| 11 | Default: `tools/scratch/` moved as-is (minus `__pycache__`). |
| 12 | Default: `tools/check-no-pii.sh` + `privacy-rules.md` exist as copies in both repos. |

Implementation notes beyond the plan:

- The four former submodules/embedded repos were **moved** into
  `armada-tools/projects/` (their git dirs converted from `.git/modules/*` to
  standalone `.git` dirs, `vela` remotes normalised to `origin`=fork /
  `upstream`=upstream), so no local branch was lost; `armada-tools` is
  git-ignored by nativizer for now (remove `/armada-tools/` from `.gitignore`
  when the repo is moved out).
- Git-ignored working data of the moved workstreams (`mac-experiment/artifacts`,
  `turnip-ai/gungnir`) went to nativizer's `artifacts/legacy/` rather than the new
  repo.
- No network push was done. Local-only branches still exist only in the moved
  clones (`projects/armor` `odin3`, `projects/armada`
  `backup/h2-overlay-bandwidth-with-preset2`, machlator `pr-presentation`/`pr-zomboid`
  etc.); push them from a clone if they should exist on the forks.
- **Probes (2026-12-25 later):** `probes/fex-cpu-probe/`, `probes/NetworkingProbe.java`,
  `probes/SteamInitProbe.java` and `probes/inspect-necesse.sh` (renamed
  `tools/probes/inspect-steam-game.sh`) moved to armada-tools `tools/probes/`;
  nativizer keeps only `probes/necesse-sim/` (its reproducer/test app).
- `just test` passes in both repos; `tools/device/target/target.sh` was exercised
  with `TARGET_LOCAL=1` (`check`, `exec`, `script`, `push`, `pull`). Building the
  new devcontainer image itself still needs the owner (`Dev Containers: Rebuild
  Container` on a checkout of `armada-tools`).

---

## 12. Assumptions made in this plan

- The current working directory is a Linux devcontainer with `/workspaces/nativizer` and
  no Docker/Podman socket; the new devcontainer image can only be built on the host.
- The Odin 3 (`odin3`) and the existing SSH/Tailscale setup remain the primary device for
  the moved tools; default host names in scripts stay `odin3`.
- `armada-tools` starts as a fresh repo with one commit; no third-party content is
  vendored; `projects/` is always the clone location.
- `nativizer` remains a maintained repo (not archived) for the runtime-swap experiment;
  `armada-tools` starts with tooling + docs and does not include nativizer's Java/Steam
  projects.

---

## 13. Suggested first implementation slice (after the answers)

1. Phase 0 branch pushes + pins.
2. Phase 1 skeleton + `projects.json` + `install.py` (small, testable immediately).
3. Phase 2 move tools + skills + docs (mechanical, reviewed by path sweep).
4. Phase 4 new devcontainer files (static checks here; owner rebuilds).
5. Phase 5 nativizer trim + `just test`.
6. Phase 6 smoke checklist, then Phase 7 publish.

