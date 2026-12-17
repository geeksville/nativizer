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
  `setsid nohup ./build.sh > ~/build.log 2>&1 </dev/null &`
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

## Checklist

- [ ] Container/image chosen for the iteration count (dnf tax paid once, not per run).
- [ ] Tree on the device; the build names a *target*, not `ninja all`.
- [ ] Artifact in its own directory, hash recorded, previous artifact kept for A/B.
- [ ] The run **verifies** which library was loaded (identity print or `/proc/<pid>/maps`).
- [ ] Logs under `$HOME`, sized; `/tmp` untouched.
- [ ] Long work detached and polled; exactly one instance running.
- [ ] Kill patterns bracketed/anchored; start and stop in separate commands.
- [ ] A leaky control exists for every knob, so `0 reports` means something.
- [ ] Big trees/cores/images reclaimed; `.so`s and small evidence kept.
