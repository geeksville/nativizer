---
name: target-container-build
description: Build, patch or rebuild a native system library (Mesa/gallium, Wine/Proton, FEX, apitrace - any C/C++ tree that needs a system toolchain) inside a Fedora podman container running on the ARM64 target, and load it without touching the read-only host. Use when the device has no compiler or gdb, when a fix or diagnostic patch must be tested on-device, when a sanitizer build is needed to see a use-after-free, or when a long build/soak must survive a lost ssh session.
---

# Building and instrumenting a system library on the target, in a container

The target (Odin 3 / Armada OS, rpm-ostree) has **no compiler and no gdb**, `/usr`
is immutable, and packages must never be installed on the host. Every build in this
repo therefore happens in a **podman container running on the device**, against a
**persistent tree in `$HOME`**, and the artifact is loaded with `LD_LIBRARY_PATH` /
`LIBGL_DRIVERS_PATH` - the system copy is never replaced, so an A/B is one
environment variable and a revert is `rm -rf`.

Worked examples: `tools/mesa-sym-build.sh` (symbolised Mesa), `tools/armada-proton-build.sh`
(Valve SDK image), `tools/fex-rebuild.sh` (FEX only, incremental), `tools/wine-patch-build.sh`,
`tools/mesa-instrument-fences.py` and `tools/mesa-fix-*.py` (patchers), plus
`scripts/build-libgallium.sh` and `scripts/run-with-driver.sh` here.
Findings: `doc/plans/eden-fex-crash.md`, `doc/bug-reports/`.

Not this skill: `debug-stacked-runtimes` (which layer owns the failure),
`reverse-engineering` (reimplementing a vendor binary), `benchmarking` (performance claims).

## The invocation

```bash
W=/var/home/armada/mesa-build            # tree on the device, outside every container
podman run --rm -v "$W:/w:Z" -w /w/mesa-26.3.1 registry.fedoraproject.org/fedora:44 bash -c '
  set -e
  dnf -y --setopt=install_weak_deps=False install ninja-build gcc gcc-c++ byacc bison \
      flex meson python3-mako python3-yaml python3-ply python3-setuptools
  ninja -C build src/gallium/targets/dri/libgallium-26.3.1.so
'
cp -f "$W/mesa-26.3.1/build/src/gallium/targets/dri/libgallium-26.3.1.so" ~/mesa-fix/
```

Why this shape:

* **`-v …:Z`** - SELinux relabel, or the container cannot write the tree.
* **the tree lives on the *device*, not in the container** - `--rm` throws the
  container away, but the tree and its `build/` must persist so ninja is incremental.
* **build the *target*, not `ninja all`** - one `.so` is seconds-to-minutes, not an hour.
  Find the exact target with `ninja -C build -t targets all | grep libgallium`.
* **`--setopt=install_weak_deps=False`** - Fedora's weak deps pull hundreds of MB.
* **never `bash -lc`** - a login shell inside Valve's SDK image resets `PATH` and the
  build tools disappear (that one cost a session).
* Mesa's build wants `CONTAINER=1 BASE_SOURCE_DATE_EPOCH=$(date +%s)`; check the
  project's `meson.build`/`meson_options.txt` for the same kind of knob.

## Make it fast (the dnf tax)

A `--rm` container re-installs the toolchain **on every run** (~115 MiB, 2-4 min) on
top of the compile. When you will iterate:

| Approach | Cost | Use when |
| --- | --- | --- |
| `--rm` + `dnf install` each run | +2-4 min per run | one-off builds |
| long-lived container: `podman run -d --name build-box -v … sleep infinity`, then `podman exec build-box bash -c '…'` | install once | 3+ iterations |
| small custom image (`FROM fedora:44` + toolchain) | built once, reusable | a project you will keep touching |
| Valve SDK image `registry.gitlab.steamos.cloud/proton/steamrt4/sdk/arm64-llvm` (~5.5 GB) | matches the shipped Proton runtime | rebuilding Proton/Wine |

These containers run **natively** (arm64 host, arm64 image) - no emulation - so build
speed is the device's CPU.

## Installing the artifact without touching the system

* Keep one directory per variant holding **just the `.so`**: `~/mesa-fix/`,
  `~/mesa-fence/`, `~/mesa-asan/`, `~/mesa-teardown/` (~25 MB each) - cheap to keep,
  and each is an A/B arm.
* Load it with the channel the app already uses: `LD_LIBRARY_PATH=$DIR` in general,
  `LIBGL_DRIVERS_PATH=$DIR` (or `MESA_LOADER_DRIVER_OVERRIDE`) for a gallium driver,
  `LD_PRELOAD` for a wrapper (apitrace's `glxtrace.so`).
* **Verify what was actually loaded** before trusting a run: print the app-visible
  identity (`GL_RENDERER`/`GL_VERSION`) and, when in doubt, check
  `/proc/<pid>/maps`. A run that silently used the *system* library is worse than no run.
* Keep the previous artifact beside the new one (`~/mesa-fix-test`, `…/fex-prev`) so
  comparing is a variable change rather than a rebuild.
* Never "install" a debug build by writing into `/usr`, `/usr/lib` or a compatibility
  tool's directory.

## Sanitizer builds (the only way to see a use-after-free)

* Configure `-Db_sanitize=address` (keep `-O1`, `b_lto=false`) in its **own build
  directory**; sharing a build dir makes ninja rebuild everything on every switch.
* The build emits `libasan.so.8` next to the artifact and it must be **preloaded from
  that directory**: `LD_PRELOAD=$DIR/libasan.so.8`. `run-with-driver.sh` does this and
  prints `asan=yes`, so a run cannot silently skip it.
* ASAN quarantines freed memory, so a genuine use-after-free aborts with **both**
  stacks instead of limping on. A clean ASAN run is the strongest *negative* evidence
  available - quote its **length and load** ("30 min, 4.8M fence waits, 0 reports"),
  never just the word "proven".
* Read the report out of the log: the `READ of size` / `freed by` / `allocated by`
  stacks are the deliverable; the fault address is not.

## Patches and instrumentation that survive `-Werror`

Instrumentation is a text patch against the tree, so make it **idempotent:
revert-then-apply** - re-running must always be safe (`tools/mesa-instrument-fences.py`):

1. `revert()` undoes every revision you ever applied (marker comments, tag lines,
   rewritten hunks); then apply. Never test "is my text already there?" instead.
2. Anchors must be unique **and** complete: anchoring on `void` + newline +
   `fd_fence_destroy` matched *inside* `static void` + newline + `fd_fence_destroy`,
   giving `static <helper> void ...` -> `error: duplicate 'static'`. Include the
   specifier, or insert *inside* the function body.
3. Put `#include`s at the **top of the file**: a mid-file `#include <fcntl.h>` collides
   with the tree's declarations (`bits/fcntl.h: two or more data types in declaration
   specifiers`).
4. Log **one tag per event** with tid and pointers into a file the harness controls
   (`FD_FREE_LOG`), so events interleave with existing traces and count with
   `sort | uniq -c`. A tag that never appears *is* a result: report "zero", not "not seen".
5. `-Werror` turns helper slips (`-Wmissing-prototypes`, `-Wimplicit-int`) into failed
   builds - compile the one file first, fix the cause, then build.
6. Keep a **leaky control** for every knob (`FD_KEEP_BO_TABLE=1 FD_KEEP_SUBMIT=1`
   restored the old behaviour), or a negative result is not believable.
7. Bound the log: consecutive per-event logging at ~5 MB/s is ~9 GB in 30 minutes.

## Long runs, and tool discipline

* Builds and soaks outlive one interaction: start them **detached** and poll.
  On Odin 3 a bare `setsid nohup ./build.sh > ~/build.log 2>&1 </dev/null &`
  is **not** enough: logind kills the ssh session scope when the connection
  ends, taking the build with it (it "vanishes" with no error). Use the user
  manager instead:
  ```bash
  ssh dev 'systemd-run --user --unit=build-box --collect \
      bash -c "cd $HOME/build && ./build.sh > ~/build.log 2>&1"'
  # poll ~/build.log; systemctl --user status build-box; journalctl --user -u build-box
  ssh dev 'systemctl --user stop build-box'    # end a soak
  ```
  A detached wrapper or `nohup`/`setsid` alone is not a substitute.
* **Never log to `/tmp` on the target**: it is a RAM-backed tmpfs (7.4 GB there). A
  7.3 GB log filled it, destabilised the device (spontaneous reboot) and made later
  runs silently un-writable.
* Keep remote commands short (the agent's shell tool caps near 30 s): poll with a few
  seconds of `sleep`, or watch a file's size stabilise, instead of one long wait.
* **Exactly one instance of anything.** A start command that looked dead after a lost
  session can fire later, leaving two soaks with interleaved counters and a confounded
  crash attribution; confirm with `pgrep -x <binary> | wc -l`.

## Getting files onto the device (winning the quoting fight)

Nested `ssh '… bash -c "… grep \"…\"" '` plus a zsh host shell plus heredocs mangles
patterns silently and killed several commands. Instead:

* write the script or patch **as a file** (editor tool), `scp` it, run it
  (`scp x.sh dev:~/dir/ && ssh dev 'bash ~/dir/x.sh'`) - that is what made the
  instrumenter reliable after hours of failed inline edits;
* no `scp`? `base64 -w0 x.sh | ssh dev 'base64 -d > ~/dir/x.sh'`;
* prefer one single-quoted remote payload with double quotes inside; multi-line shell
  logic belongs in a file.

## Killing things safely (the self-match trap)

`pkill -f <pattern>` matches **your own ssh command line** whenever that text appears
in it - the session dies with exit 255 and no output (twice here):

* bracket the pattern: `pkill -f '[s]oak2.sh'`;
* or anchor it: `pkill -f '^bash .*eden-diag/soak2\.sh'`;
* or `pgrep -f …` then `kill <pid>`.

Never leave an unbracketed mention of the same path elsewhere in that command (e.g. a
`setsid … soak2.sh` start beside the `pkill`). Start and stop in separate commands.

## Armada packages and PRs

Work on Armada OS lives in the `armada/` submodule (`origin` =
`https://github.com/geeksville/armada.git` fork, `upstream` =
`https://github.com/armada-os/armada.git`). A package change is a patch series,
not a rebuild of a `.so` you load with `LD_LIBRARY_PATH`:

* **Branches and rules:** work on a branch off `origin/main`/`upstream/main`, keep
  the superproject gitlink updated, push WIP/PR branches to `origin` and open PRs
  against `armada-os/armada:main`. `armada/AGENTS.md` applies: do not commit/push/
  open PRs/post comments unless the human explicitly asks; draft text in the
  conversation. Commits/patch `From:` use the human identity
  (`Kevin Hester <kevinh@geeksville.com>`); ASCII-only comments/docs; comments
  explain constraints, not history; no first-person voice.
* **Patch layout:** `packages/<pkg>/patches/NNNN-<slug>.patch` (numbered output of
  `git format-patch`), a row per patch in `packages/<pkg>/PATCHES.md`
  (`source:` pinned URL or `armada`, `upstream:` URL/`local`/`unknown`, `notes:`
  only when deviating), and the package's `build.sh`/spec lists the patch and its
  tests (e.g. `%meson_test`). Verify every patch applies cleanly
  (`git am`/`patch --fuzz=0`) before building.
* **Build on the device:** Armada's `packages/build-local.sh <pkg>` runs the
  package's `build.sh` in the pinned builder container (`packages/toolchain.env`
  `BUILDER_IMAGE`, per-package `BASE.env`/`RELEASE.env`). Copy the `armada/` tree
  to odin3 and run it there; long builds use the `systemd-run --user` pattern
  above. Record the output RPM name, size and sha256 (e.g.
  `mangohud-0.8.4-1.fc44.armada.aarch64.rpm`, `artifacts/h2-armada-changes/`).
* **Test non-destructively where possible:** a user copy via an environment
  override (`GAMESCOPE_BIN` in `~/.config/gamescope-session-plus/sessions.d/steam`,
  extracted RPM binaries on `PATH`), or install the RPM only after a backup; remove
  the override/temp dirs and restore the stock binary afterwards.
* **Worked examples:** `packages/armada-turnip/patches/0034-…` (A8xx `HYBRID`
  autotune, `doc/reports/pr-hybrid.md`), `packages/mangohud/patches/0012-…` +
  `system_files/.../sessions.d/steam` (overlay bandwidth, PR #1150). Keep the
  measurement record in `doc/plans/` / `doc/reports/` and raw data under
  `artifacts/`.

## Evidence and cores

* No gdb/strace on the device: `coredumpctl list|info <pid>`, `journalctl -b -1 -k`
  (OOM/panic), `/var/lib/systemd/coredump`.
* For real symbol work use the `localhost/gdb:44` container built here (Fedora 44 +
  gdb): copy in the core and the matching `debug-*.rpm` for the failing library.
* Keep the **symbolised text** (`doc/bug-reports/.../symbolised-stacks-*.md`) and a
  small core if it is the only copy of a finding; a 20 GB core whose stacks are already
  extracted is disposable.

## Reclaiming space, and what to keep

Sizes seen here: source/build trees 0.6-25 GB, one core 20 GB, podman images 5-6 GB,
each `.so` variant ~25 MB.

```bash
du -sh /var/home/$USER/* | sort -h | tail     # what grew
podman system df; podman images               # images and reclaimable
```

* **Keep**: every built `.so` still in an A/B (~25 MB each), the small scripts and
  logs, a `gdb` container, one `fedora:44` base image, and a backup of any shipped
  library you may need to revert to.
* **Delete**: source/build trees (recreatable with these scripts), multi-GB cores whose
  stacks are in a doc, dangling/duplicate images (`<none>`, a second `fedora` pull),
  and the 5.5 GB SDK image once no Proton rebuild is planned.
* Check `/tmp` as well - a full RAM tmpfs is a device-wide problem, not just a log problem.
* **Price a cleanup before promising it.** The target's `/var/home` is **btrfs with
  `compress=zstd:1`**, where `du` reports *apparent* size: trees and cores that look
  like 50 GB can occupy ~16 GB, and that is what `df` will return when they are
  deleted. Use `sudo btrfs filesystem usage /` (or `compsize`) for the real figure,
  and check `btrfs subvolume list` (snapshots) plus `sudo lsof +L1` (deleted but open)
  if `df` does not move at all.

## Device state, backup and restore

- **Back up odin3 before wiping/flashing** with `tools/odin3-backup/`:
  `odin3-backup.sh backup` writes `<SD>/odin3-backup/` (groups: `etc`, `accounts`,
  `ssh`, `tailscale`, `wifi`, `vela-npu`, `homebrew`, `machlator-dev`, `home-config`,
  `nativizer`; opt-in `apps`/`games`/`machlator`/`eden-debug`) with
  `manifest.json` + sha256; `status --verify` checks it; the README has the
  post-reinstall restore runbook (`restore [--dry-run]`, `--groups`, Tailscale
  node state + SSH, NM profiles, sysext refresh). Backup files hold secrets
  (shadow hash, wifi PSK, tailscale state) and are `0700`/`0600` root.
- **The SD card is btrfs (`label sd1tb`, `compress=zstd:3`, GPT) mounted at
  `/run/media/armada/sd1tb`** (plus `/run/media/sd1tb` compat symlink). Armada's
  stock automount (`/usr/lib/hwsupport/steamos-automount.sh`) **only accepts
  ext4** and logs `wrong fstype: btrfs` (harmless), so btrfs SD cards are
  handled generically: `/etc/armada/sd-btrfs-mount.sh` (add/remove: mount any
  `mmcblk*p*` btrfs SD partition at `/run/media/armada/<label>` with
  `noatime,compress=zstd:3,discard=async`, set the root `compression` property,
  create `steamapps/` owned 1000:1000, add the `/run/media/<label>` symlink;
  remove unmounts and cleans symlinks) triggered by
  `/etc/udev/rules.d/99-zz-armada-sd-btrfs.rules` (`systemd-run` on add/remove).
  On a **physical pull** the `/dev` node and sysfs `device/type` are gone and
  btrfs shows the mount source as `<missing disk>`, so `findmnt --source` cannot
  match; the `remove` handler therefore also unmounts stale btrfs mounts under
  `/run/media/armada/*` with a missing device, and `add` lazily unmounts a stale
  mount at the target path before mounting the fresh card.
  `tools/armada-btrfs.sh` on the device formats a non-btrfs card (with a warning
  + confirmation), skips the format when already btrfs, writes the Steam
  `steamapps/` skeleton + ownership + zstd:3 property, installs/enables the
  mounter + rule and triggers the mount. **Never mount such a card at a
  temporary path while it has `steamapps/`** — Steam notices any mounted drive
  with `steamapps/` and adds it to `libraryfolders.vdf` (a stray `/tmp/…`
  library needs an sddm stop + `libraryfolders.vdf` edit to remove). Root subvol
  `libraryfolder.vdf` holds the Steam contentid; both mounter files are in the
  `odin3-backup` `etc` group.
- **Leave the device in its stock state after experiments:** `armada-power profile
  balanced`; stock FEX prefix (`system.reg`/`system32`, see the `armor-translator`
  skill); stock `/usr/bin/gamescope` and `/usr/bin/mangoapp` (remove any
  `sessions.d/steam` `GAMESCOPE_BIN` override); no temp user drivers or `~/h2-build`/
  `~/mh-test` dirs; check with `pgrep`/`ps` that no test game/logger/soak is still
  running. The archive of odin3-only cleanup scripts is
  `tools/scratch/odin3-home-20261222/`.
- Clean big trees/cores/images as described above; keep the small evidence and one
  A/B artifact per variant.

## Checklist

- [ ] Container/image chosen for the iteration count (dnf tax paid once, not per run).
- [ ] Tree on the device; the build names a *target*, not `ninja all`.
- [ ] Artifact in its own directory, hash recorded, previous artifact kept for A/B.
- [ ] The run **verifies** which library was loaded (identity print or `/proc/<pid>/maps`).
- [ ] Logs under `$HOME`, sized; `/tmp` untouched.
- [ ] Long work detached and polled (`systemd-run --user` on odin3; `setsid`/`nohup`
      alone dies with the ssh session); exactly one instance running.
- [ ] Kill patterns bracketed/anchored; start and stop in separate commands.
- [ ] A leaky control exists for every knob, so `0 reports` means something.
- [ ] Big trees/cores/images reclaimed; `.so`s and small evidence kept.
- [ ] Device state restored (Balanced profile, stock prefix/gamescope/mangoapp, no
      stray processes); pre-wipe backup in `tools/odin3-backup/` if it was ever needed.
