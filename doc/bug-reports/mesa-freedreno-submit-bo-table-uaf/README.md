# Reproducer: freedreno threaded-context submit/ring use-after-free

Companion to [`../mesa-freedreno-submit-bo-table-uaf.md`](../mesa-freedreno-submit-bo-table-uaf.md).
The verified reproduction is the game (Eden Crafters, Steam app `2570210`, on an
Adreno 830 device running OpenGL through the threaded context); this harness
targets the *same* race so a reviewer can A/B a Mesa build without the game.

**Status: does not reproduce this crash on device (measured 2026-12-15).** On the
Odin 3 (Adreno 830, Armada OS, Mesa 26.3.1):

| run | renderer | config | result |
| --- | --- | --- | --- |
| render-target churn only, 1 thread, 60 s | Adreno 830 (freedreno) | tc on | survived 16.3M iterations, `exit=0` |
| + real texture uploads & stream-buffer churn, 2 threads | Adreno 830 (freedreno) | tc on | `malloc(): unaligned tcache chunk detected`, `exit=134` |
| same | Adreno 830 (freedreno) | `GALLIUM_THREAD=0` | same abort, `exit=134` |
| same | llvmpipe (LLVM 22) | software | survived, `exit=0` |

So the harness *does* reach the driver - it now prints `EGL_VERSION`, `GL_VENDOR`,
`GL_RENDERER` and `GL_VERSION` at startup precisely so this can be checked - but the
abort it trips is **not** the reported tc-worker `hash_table_search()` SEGV: it also
happens with the threaded context disabled (`GALLIUM_THREAD=0`, which the reported
bug requires) and it does not happen on llvmpipe. It looks like a *separate*
freedreno heap-corruption symptom (a candidate for a second report). **The verified
reproduction remains the game** (Eden Crafters, Steam `2570210`) together with the
leak/AB diagnostics in the linked report.

### 2026-12-16: rewritten to the shape the crash actually has, and re-run

The first harness had two structural problems (both now fixed) and one environment problem.  It still
does not reproduce, which is itself the result:

| problem in the old `repro.c` | what the rewrite does |
| --- | --- |
| one EGL context **per thread** - i.e. several `pipe_context`s, which is *not* what the game has (measured there: **one** context, used by two threads) | **one** GLX context, handed between the threads under a mutex, so only one thread is in it at a time (the rule we measured holding) |
| never presented anything, so the captured *use* path was never exercised | a present thread calls `glXSwapBuffers()` on a real window, which is the `loader_dri3_swap_buffers_msc()` path from the crash cores |
| headless-only on the device (`EGL_PLATFORM=surfaceless`), because a window Steam had not launched was not presented/focused in Game Mode | runs **windowed** now: with the device on a plain KDE/Wayland desktop, `DISPLAY=:0` + the session `XAUTHORITY` gives `freedreno / Adreno (TM) 830 / Mesa 26.3.1, GL 4.6 (Compatibility)` |
| one lock + one `glXMakeCurrent` per single operation, so the tc queue was always drained and the worker was never behind | `--burst N` (default 32) does N operations per context handoff |

Results with the rewritten harness (stock Mesa 26.3.1, `MESA_GLTHREAD=true GALLIUM_THREAD=1`,
`DISPLAY=:0`):

| run | result |
| --- | --- |
| `--seconds 15` (default: window, 2 churn threads, burst 32) | survived: 1745 frames, 16k churn ops |
| `--seconds 45 --churn-threads 4 --burst 64 --fbos 64` | survived: 964k churn ops, 2377 frames, clean exit (a mid-run poll made this look stuck - it was not) |
| `--seconds 25 --no-tex --churn-threads 2` | survived: 438k churn ops - the old harness's `malloc(): unaligned tcache chunk detected` does **not** appear in this shape |

So getting the structure right was not sufficient, and **the game remains the reproduction**.  What the
harness is now is a faithful skeleton on the game's own API path (GLX on X11/Xwayland, one context, two
threads) that takes a driver build with `MESA_LIB=<dir> ./run.sh` and prints the `libgallium` it
actually mapped (read from `/proc/self/maps`), so a candidate change can at least be checked for
*behaviour* differences even though this does not crash.  No SIGSEGV, no core, and no
`hash_table_search()` frame appeared in any of these runs.

### Driver builds available on the device, for an A/B

| build | path | sha256 (first 16) |
| --- | --- | --- |
| stock 26.3.1 | `/usr/lib64/libgallium-26.3.1.so` | `0bdfd7e485847256` |
| the validated fix | `~/mesa-fix-test/libgallium-26.3.1.so` (== `~/mesa-fix/…`) | `28d114868c2c7065` |

`LD_LIBRARY_PATH` works because the desktop session maps a plain `/usr/lib64/libgallium-26.3.1.so`
(unlike the Proton mount namespace, which maps a content-hash `.file` name).

Caveat worth writing down: `grep`ping a *linked* `.so` for the patch's symbol is **not** a reliable
check - `fd_batch_defer_cleanup` is not in the final image.  The reliable one: the tree's
`libfreedreno.a` contains that symbol, ninja recompiled those objects and relinked the `.so` from them,
and a rebuild reproduces the file byte-for-byte (Mesa's build is reproducible), so `28d114868c2c7065`
is built from the fixed sources.

### Launched as a game would be, in Game Mode (same day, later)

The device was switched back to Game Mode (gamescope: `gamescope-session-plus steam`, `Xwayland :0`).
A window from a plain ssh session is not presented there, so the harness is launched with the
**session's own environment**, read from the running session instead of guessed:

```sh
DISPLAY=:0 XDG_RUNTIME_DIR=/run/user/1000 \
LD_PRELOAD=/usr/lib64/libXrandr.so.2 \      # what Armada's launch wrapper sets for Steam
GAMESCOPE_WAYLAND_DISPLAY=gamescope-0 \
./run.sh --fullscreen --seconds 45 --churn-threads 2 --burst 64
```

`--fullscreen` (new) sizes the window to the screen and sends `_NET_WM_STATE_FULLSCREEN`, because
gamescope only treats a window as a game - and direct-scans it - when it is fullscreen.  The window
must **not** be focused explicitly: gamescope's WM keeps it unmapped until it has decided, so an
`XSetInputFocus()` there fails with `BadMatch` and kills the process before GL init.

It runs: fullscreen 1920x1080, `freedreno / Adreno (TM) 830 / Mesa 26.3.1`, ~120 fps
(`t=10s frames=1157`).  Still **no crash and no core**, so Game Mode did not change the outcome.

One harness limitation seen there, worth knowing before reading anything into a run: with a fullscreen
window the churn side can stall for *several seconds at a time* (`churn_ops` sat at 20608 from t=10s to
t=20s while `frames` kept rising, then caught up - 491k by t=40s).  The present thread holds the GL lock
across a swap that is waiting on direct scanout, so the churn threads are starved in bursts.  That is a
property of this test, not of the driver; the run still completed (3813 frames, 491392 churn ops, no
SIGSEGV, no new core).  Use the windowed/composited mode (no `--fullscreen`) for steady load, and treat
`--fullscreen` as the "is it presented like a game at all" check.

### Launched *by Steam* in Game Mode - the one that actually gets composited

Everything launched from ssh was never composited.  Confirmed by eye: nothing ever appeared on the
display.  A window from a process Steam did not launch is simply not presented on this device, so the
only faithful way to run the harness "like a game" is to make **Steam** launch it:

1. add the stand-in script (in the device home directory, `steam-repro.sh`, also copied as
   `steam-repro`) as a **non-Steam game** in the Steam UI and launch it from Game Mode;
2. it logs to `/tmp/steam-repro.log` and dumps the environment Steam provided (allowlisted, identity
   variables dropped) to `/tmp/steam-repro.env`, so a run can be verified entirely over ssh.

That works - the window is composited - and this is what Steam actually gives a native game here
(first time we could see it; device paths elided):

| variable | value |
| --- | --- |
| `DISPLAY` | **`:1`**, not `:0` - Steam launches games on gamescope's game display |
| `LD_PRELOAD` | `/usr/lib64/libXrandr.so.2` plus Steam's overlay renderer (the x86 ones fail to preload and are ignored) |
| `LD_LIBRARY_PATH` | Steam runtime dirs (`steamrtarm64`, `.../lib/aarch64-linux-gnu`, `.../linuxarm64`) |
| `MESA_*` | `MESA_GLSL_CACHE_DIR` = the Steam per-app shader cache, `MESA_DISK_CACHE_SINGLE_FILE=1`, read-only Steam cache DBs |
| `GAMESCOPE_*` | `ENABLE_GAMESCOPE_WSI=1`, `GAMESCOPE_DISABLE_ASYNC_FLIPS=1`, `GAMESCOPE_FORCE_VULKAN_REALTIME=1`, the limiter file, and `GAMESCOPE_STATS` pointing at the **real** stats pipe (`/run/user/1000/gamescope.<rand>/stats.pipe`, not the `gamescope-stats` symlink) |
| `DXVK_*`, `MANGOHUD_CONFIGFILE` | set for the app even though it is neither a Vulkan nor a wine title |

Result of the Steam-launched run (stock Mesa 26.3.1): the usual workload for 600 s at ~30k churn ops/s
with **no SIGSEGV and no new core** - `systemd-coredump` gained nothing, and the only `repro` cores on
the device are from the previous day: `SIGABRT`s from the *old* harness's `malloc(): unaligned tcache
Applied to the Steam-launched run above: `SURVIVED: 520.4s, 53507 frames, 4931968 churn ops`, no core.

### v3 of the harness: one app thread, no sync, a scene-like frame

v2 (the version that 520 s run used) had three defects that made it useless as a reproducer.  All three
were found by re-reading the captured stacks, not by guessing:

| defect in v2 | why it mattered | v3 |
| --- | --- | --- |
| it used **two app threads**, a mutex, and a `glXMakeCurrent` handoff per section | the stacks do not show two *app* threads - they show one app thread and the **tc worker**, and the worker is the side that *frees* submits, from inside a blit it is executing.  The handoff also forces a sync at every switch, so recorded work never survives one: the interleaving becomes impossible by construction | **one** app thread, context current for the whole run, no app-side synchronisation |
| the work was microscopic (~5 calls, ~3 BOs per submit) | `check_append_bo()` only reaches the faulting `_mesa_hash_table_search_pre_hashed()` when a BO's cached index is stale *for this submit*, i.e. when a submit touches many distinct BOs.  A loop reusing three BOs takes the fast path forever, so the function that faults is barely executed | a scene-like frame: `--objects` distinct textures **and** buffers, every draw *samples* a distinct texture (so the resource-read path fires), 128 draws/frame by default |
| it did not do the work the *worker* turns into the flush cascade | the captured free path is the worker executing `fd_blit -> fd_batch_flush -> fd_submit_sp_flush -> flush_submit_list -> fd_submit_del` | `--mipmaps`, `--blits`, `--texsub`, plus render-target churn whose deletion lands a few frames later so the retired target's batch is still referenced |

Flags now: `--seconds --objects --draws --slots --churn --blits --texsub --mipmaps --finish-every
--fullscreen --pbuffer --no-swap --width --height`.  v2's `--burst`, `--churn-threads`,
`--single-thread` and `--no-tex` are gone with the threading model.

Smoke numbers (pbuffer, `--no-swap`, 8 s, *half* the defaults): 16 218 frames, 518 976 draws, 129 744
texture updates, 64 872 mipmap generations, 64 872 blits, 129 744 render targets churned - two orders of
magnitude more driver work than v2, at ~2 000 fps of that shape.

The honest limit is unchanged: the fast/slow split inside `check_append_bo()` is driver-side, so only the
instrumented build can confirm the fault site is reached.  v3 makes the workload *plausible* - big
submits, no app-side sync, the worker doing blits - instead of pathological.

First Steam-launched v3 run (stock Mesa 26.3.1, fullscreen, `objects=256 draws=128`): ~120 fps
(vsync-limited), **~15 000 draws/s**, 4 788 mipmap generations and 9 576 blits per 10 s, 9 576 render
targets churned per 10 s, **296 distinct-BO touches per frame** - and no crash (no new core) at t=30s.

### The decisive measurement: run the *instrumented* driver through the same shortcut

Since a negative from the workload is weak, the next step is not more workload guessing but counting.
The logging-only instrumented `libgallium` (pristine plus `FREE`/`USE` logging in
`fd_submit_sp_destroy()`/`check_append_bo()` and the context/flush diagnostics - no behaviour change) is
already built on the device, and the A/B knob routes the *game-like* Steam launch at it:

* `echo <home>/mesa-sym-run > <home>/mesa-lib-dir` - the instrumented build;
* the wrapper exports `FD_FREE_LOG` / `FD_DIAG_LOG`, so the run writes them even though Steam supplies
  the environment.

What that answers, without any inference:

| outcome | meaning |
| --- | --- |
| `USE` events (a `check_append_bo()` call on an already-destroyed submit) | the harness **does** reproduce the lifetime violation - a standalone reproducer, even if it does not crash |
| many `FREE` events but no `USE` | submits are being torn down, but the walk never lands on a dead one - the workload needs different lifetime patterns |
| no `FREE` at all | nothing is being torn down; the churn is not reaching `cleanup_submit()` |

and the same build's `FLUSH`/`CTXINIT` diagnostics give the per-context flush counts for the harness, to
compare against the game's 2 294-9 751.

#### Result: the harness does **not** reproduce it - ASAN settles it

Run through the wrapper (so the knob and `LD_LIBRARY_PATH` apply; the repro prints the instrumented
`libgallium` it mapped, which is how the A/B is verified):

| run | `FREE` | `USE` (address matches a destroyed submit) | crash |
| --- | --- | --- | --- |
| default shape (`objects=256 draws=128`), 18 s, 120 fps | 176 605 | **3 661** | no |
| `--draws 2048 --objects 1024`, 15 s, 51 fps | 369 375 | **2 287** | no |
| `--tex-size 4 --objects 4096 --draws 8192`, 14 s, 11 fps | 273 859 | **1 149** | no |
| **the same workload against an ASAN-built `libgallium`** (`-Db_sanitize=address`, 40 s, 120 fps, 613 376 draws) | 389 949 | **63** | **no ASAN report at all** |

Those `USE` counts are the detector's *upper bound*: it matches the freed pointer, so a recycled address
counts as a use too.  The ASAN run proves that in a process this small they are **recycling, not real
uses** - ASAN quarantines freed memory, so a genuine walk of a freed `bo_table` *must* abort, and it never
did (the wrapper logged `ASAN preloaded from ...`, so the instrument was live; `sessiond-coredump` gained
nothing either).

So: **the harness does not reproduce the bug, not even the lifetime violation.**  The `USE` numbers above
must not be read as evidence of it.  The game remains the reproduction, and its evidence stands
independently: the crash cores (worker `gdrv0`, `ht->table` NULL), and the one free/use pair that was on
record with the two sides on *different threads* - neither depends on this pointer-matching detector.

Two attempts to make the harness fault anyway failed for instructive reasons:

* `MALLOC_PERTURB_=165` changed nothing: the submit and its `bo_table` are **ralloc/Mesa-managed**, not
  glibc-malloc'd, so the libc poisoner never touches them;
* a much larger command stream (2 048 draws/frame, 1 024 objects) roughly doubled the free rate without
  changing the outcome - the freed slabs stay inside Mesa's pools either way.

What the harness is good for, then: exercising the driver hard in the real Steam launch path, and being a
workload a candidate change can be checked against for *behaviour* (via the knob / `MESA_LIB`, with the
mapped-library line making the A/B trustworthy).  It is not a reproducer, and `USE` counts from it are
not a metric.

#### Checkpoint on the fixed build: `USE = 0`, but 0 frees as well (and why that is weak)

Built a **fixed + instrumented** `libgallium` (the FREE/USE logging on top of the patched tree:
`fd_batch_defer_cleanup` present in the tree objects, `fd_free_log` present in the linked `.so`) and ran
the same harness against it.  The repro prints the mapped library, so the A/B is verified; both runs
completed normally at ~100-120 fps:

| run (fixed + instrumented) | `FREE` | `USE` |
| --- | --- | --- |
| default shape, 15 s | **0** | **0** |
| `--slots 2 --churn 2 --draws 64 --objects 128`, 15 s (aggressive eviction) | **0** | **0** |

`USE = 0` is the desired answer, but here it is **trivially true**: with the fix, submits are not
destroyed at all during this workload - teardown is deferred and the batch cache keeps batches alive - so
nothing can be used after being freed.  That matches what the fix rationale recorded on the game ("the
counters showed `FREE = 0` for that whole session ... the *expected* shape rather than a leak"), and it
means this harness is a *weak* regression check for the fix as it stands.  A discriminating check needs a
workload that forces batch destruction on the *fixed* build too (longer runs, forced batch-cache
eviction, or context teardown at exit) - the knob plus the wrapper make that a one-line A/B.

Device note for anyone repeating this: on this unit `mangoapp` (gamescope's HUD helper) crash-loops after
heavy GPU runs, one core every ~2 s, so "no new core" must be read by executable name (`repro`), not by
counting the coredump directory.

### A deterministic standalone crash: AddressSanitizer

The three shapes above show the harness *performs* the use-after-free but never faults, because the freed
submit's memory is neither poisoned (it is ralloc-managed; `MALLOC_PERTURB_` cannot reach it) nor reused
destructively in a small process.  The instrument that makes it deterministic is ASAN: build `libgallium`
with `-Db_sanitize=address`, preload `libasan`, and freed memory is quarantined - so the first walk of a
freed `bo_table` aborts, with a report naming both the free and the use.

The device-side scripts used for it (kept on the device, not in this repo):

| script | purpose |
| --- | --- |
| `asan-inner.sh` (in the mesa tree dir) | container side: `meson setup --reconfigure build ... -Db_sanitize=address` on the pristine + FREE/USE-instrumented tree, `ninja` the dri target, copy `libasan.so.8` out |
| `asan-build.sh` | host side: run the container build, collect `mesa-asan/{libgallium-26.3.1.so,libasan.so.8}` |
| `asan-run.sh` | wait for the build, point the A/B knob at `mesa-asan`, run the harness through the wrapper for 40 s, log the exit code and the FREE/USE counts |
| `steam-repro.sh` | the stand-in "game": preloads `libasan.so.8` from the knob directory when present (`ASAN_OPTIONS=detect_leaks=0:abort_on_error=1:quarantine_size_mb=512`) |

Reading the output: this is a *diagnostic*, not a fix - it proves where the walk lands.  It also doubles as
the discriminating regression check the fixed-build checkpoint above lacks: with the fix, the same run
should not abort.

#### Ordering variants, derived from the stacks - still no reproduction

The stacks say the *free* side is the **worker** running
`fd_blit -> fd_batch_flush -> ... -> fd_submit_del -> fd_submit_sp_destroy`, while the *use* side is the
**app thread** inside SwapBuffers doing
`fd_batch_from_fb -> alloc_batch_locked -> fd_batch_create -> ... -> check_append_bo`.  So the harness was
extended with exactly the levers that ordering implies, and every variant was run against the ASAN build
(any genuine UAF aborts immediately, with both stacks):

| lever added to `repro.c` | why |
| --- | --- |
| vsync disabled (`glXSwapIntervalEXT(...,0)` plus `vblank_mode=0`) | with vsync the swap blocks, `_tc_sync()` drains the worker, and it is never behind |
| non-waiting hand-off (`glFlush()` inside the draw loop, N per frame) | hands the current batch to the worker *without* waiting, so the app keeps allocating batches while older ones are still executing |
| destroy the target that was just used (flush, delete that FBO+texture, keep drawing) | produces the captured ordering: a batch's flush is in flight when its submit is torn down |
| larger render targets (`--slot-size`) and a tiny slot pool | game-like object sizes and forced batch-cache churn |

| run | frames | draws | churns | ASAN reports |
| --- | --- | --- | --- | --- |
| M1 `--destroy-just-used --flushes-per-frame 8` | 8 489 (212 fps) | 1 086 592 | 76 401 | **0** |
| M2 `--no-vsync --destroy-just-used --flushes-per-frame 32 --slot-size 512 --slots 8 --churn 4` | 5 783 (193 fps) | 740 224 | 28 915 | **0** |
| M3 `--no-vsync --destroy-just-used --flushes-per-frame 16 --tex-size 8 --objects 512 --draws 512 --slots 8 --churn 4` | 4 145 (138 fps) | 2 122 240 | 20 725 | **0** |

Two million draws, tens of thousands of render-target teardowns, and the app-side flush/destroy ordering
built deliberately - with no use-after-free ASAN can see.  The *rate* comparison makes the point sharper:
the game tore down ~1 302 submits in ~2 minutes (~11/s) and raced; this harness tears down
20 000-76 000 per run (~1 000-2 500/s) and never races.  Volume is plainly not the variable, so the
trigger is something specific to the application's own resource/batch usage pattern.

That closes the standalone-reproducer line as a **negative result measured with a sound instrument**, and
leaves the game as the reproduction.

A/B without touching Steam again: write one line into `<home>/mesa-lib-dir` (a directory holding a
`libgallium-26.3.1.so`) and the same shortcut runs the harness against that build instead of the system
one; the wrapper puts it on `LD_LIBRARY_PATH` and the repro prints which `libgallium` it mapped.

Cosmetic harness fix from this run: `--fullscreen` now uses the *drawable's* size for the viewport.
Before that, a 640x480 viewport in a 1920x1080 window is what "a blue square in the bottom-left of an
otherwise blank screen" was.

## The race, in three lines

```
app thread   destroy render targets/buffers -> batch cache eviction
             -> __fd_batch_destroy_locked() -> cleanup_submit() -> fd_submit_del()
tc worker    recorded driver calls -> fd_ringbuffer_sp_attach_bo_nonobj()
             -> check_append_bo(submit->bo_table) -> hash_table_search()
```

`fd_submit_sp_destroy()` frees the submit's two BO hash tables *and* recycles
its ring slab pool on **any** last-unref, so the worker can walk a submit that is
already gone (SIGSEGV in `hash_table_search()` on the `gdrv0` thread).

## Build and run

```sh
./build.sh            # needs GLX + X11 + desktop-GL headers (see build.sh)
DISPLAY=:0 ./run.sh                       # windowed, 60 s, 2 churn threads, burst 32
MESA_LIB=$HOME/mesa-fix-test ./run.sh     # the same run against another libgallium
./run.sh --seconds 45 --churn-threads 4 --burst 64 --fbos 64
./run.sh --no-tex                         # renderbuffers instead of textures
./run.sh --no-swap                        # control: churn without presenting
./run.sh --single-thread                  # control: no second app thread
```

Run it on the device with the Mesa build under test:

```sh
# system Mesa
./run.sh --seconds 300
# or a patched libgallium, e.g. the one built for the ARM64 handset:
LD_LIBRARY_PATH=$HOME/mesa-fix ./run.sh --seconds 300
```

On the device's desktop session (the recipe used for the 2026-12-16 runs).  The session's X cookie
file is whatever Xwayland was started with (`ps -o args= -C Xwayland` prints it), and the driver is
printed at startup so a software fallback cannot be mistaken for a pass:

```sh
DISPLAY=:0 XAUTHORITY=/run/user/1000/xauth_XXXXXX XDG_RUNTIME_DIR=/run/user/1000 \
    MESA_GLTHREAD=true GALLIUM_THREAD=1 ./repro --seconds 60 --fbos 64 --burst 64
```

`--pbuffer` gives a display-less drawable, but the present thread only swaps on a window, so the
default windowed run is the one that exercises the crash's use path.

Expected (the design intent): with the bug, a crash (exit 139) in `hash_table_search()` on `gdrv0`;
with [`0001-freedreno-...raced-by-th.patch`](0001-freedreno-fix-submit-ring-use-after-free-raced-by-th.patch)
applied, it runs to completion (`[repro] survived: ...`).  **This is not what happens in practice**: see
the 2026-12-16 section above - the rewritten harness survives on stock Mesa, so this workload does not
reproduce the crash yet and the game remains the reproduction.

## Bracketing the mechanism (why each ingredient matters)

| setting | expectation |
| --- | --- |
| `MESA_GLTHREAD=true GALLIUM_THREAD=1` | the racing configuration (default of `run.sh`) |
| `GALLIUM_THREAD=0` | no tc worker: the crash disappears (diagnostic only) |
| `MESA_GLTHREAD=false` | no threaded context at all: no crash |
| `MESA_SHADER_CACHE_DISABLE=true` | unrelated (ruled out during diagnosis) |
| `--single-thread` | one thread does both jobs (no second app thread) |
| `--no-swap` | churn without presenting (no `loader_dri3_swap_buffers_msc()`) |
| `--no-tex` | renderbuffers instead of textures |
| `--burst N` | operations per context handoff - the pressure knob that keeps the worker behind |
| `--finish-every N` | inserts a `glFinish()` every N operations (should *hide* the race) |

## Files

| file | purpose |
| --- | --- |
| `repro.c` | the stress test (EGL/GLES2, render-target churn + no `glFinish`) |
| `build.sh` | builds `./repro` |
| `run.sh` | runs it with the threaded context enabled |
| `0001-*.patch` | the fix, as a GitLab-ready commit (`git am`-able) |
| `MR-description.md` | draft merge-request text |
| `fix-rationale.md` | why the fix is shaped this way, and every alternative that was tried |
| `rob-response.md` | answers to the reviewer's questions (contexts, threads, merging, a trace) |
| `symbolised-stacks-20261216.md` | all-thread dump at the SIGSEGV, symbolised |
| `make-patch.sh` | regenerate `0001-*.patch` with your own git identity |

The bundled `0001-*.patch` has its author identity redacted (repo rule: no
personal data in commits). Run `./make-patch.sh` to regenerate it with your own
git identity before `git am`, or just push the branch from `artifacts/mesa`.

### apitrace on the real game (2026-12-16)

Rob asked for an apitrace capture ("even if we couldn't repro the issue by playing back the trace, it
would give me a better idea of what the app is doing").  That worked, on the *host* side - the part that
actually talks to the driver:

* **how**: apitrace is built for aarch64 in the Fedora container with `-DENABLE_GUI=OFF` (note: its
  submodules are required, and CMake 4.x needs `-DCMAKE_POLICY_VERSION_MINIMUM=3.5` for it to configure),
  and the GLX wrapper is preloaded with `LD_PRELOAD`.  The game is started through the **real Steam
  chain**: `armada-game-launch -> steam-launch-wrapper -> reaper -> SteamLinuxRuntime_4-arm64
  _v2-entry-point -> armada-proton -> the game's `java.exe``.  The wrapper reports interposing the host
  load inside the wine process:
  `apitrace: redirecting dlopen("libGL.so.1", ...) from .../armada-proton/files/lib/wine...`
* **result**: a valid trace of the failing run - **860 frames, ~555 MB of call data (311 MB packed)**.
  The game reached `Ready.` (in world), the reporter reproduced the failure by playing, and the process
  then died at that moment (its log ends there).  That run left **no core**, while earlier runs of the same
  failure did produce SIGSEGV cores from the game's compat process - so the trace documents the failing
  session, but this particular file does not prove the driver-side fault.
* **PII**: the trace contains no account identifiers (checked for SteamID64 and login-name shapes: 0 hits),
  so unlike the game's own log it can be shared.  It may contain asset paths and shader sources.
* **what the failure region looks like** (trimmed to the last 160 frames = 40.9 MB): the frames are
  *small* - every one of the 160 is under 1 000 GL calls, ~30 `glUseProgram` per frame (tens of draws),
  with `glGetIntegerv` the second most frequent call.  At the moment it fails this app is therefore **not**
  doing large frames, which rules out frame size as the trigger and points back at ordering/lifetime.

#### What the app is actually doing at the point of failure

The trace answers the question the whole harness exercise was circling, and it answers it the other way:

| measurement (failure region = last 160 frames, 22 057 GL calls, ~138/frame) | count |
| --- | --- |
| `glBindFramebuffer` | 1 282 |
| `glBufferData` | 424 |
| `glViewport` | 320 |
| `glDrawElementsBaseVertex` | **160 - exactly one draw per frame** |
| `glDeleteTextures` / `glDeleteFramebuffers` | **0** |
| `glBlitFramebuffer` / `glGenerateMipmap` / `glTexSubImage2D` / `glReadPixels` | **0** |

And over the whole 860-frame run: 526 frames at 100-199 calls, 178 at 300-399, 111 at 700-799, and four
outliers (1 100, 1 900, 8 800, 27 000 calls - the heavy ones, presumably asset loading).

So at the moment it fails this app is a *light* GL client (~138 calls/frame, one draw per frame) that is
**not deleting or blitting anything**. That matters: the teardown that races the worker in this bug is not
being driven by the application's own `glDelete*` calls in that window - it comes from the driver's own
batch/GMEM/submit machinery.  It also explains, in hindsight, why the harness never reproduced it: its
whole workload was built around aggressive `glDeleteFramebuffers`/`glDeleteTextures`/`glBlitFramebuffer`
churn, i.e. a teardown source this app does not use at that point.

Artifacts: the trimmed trace (160 frames, 40.9 MB) and the two histograms are kept under
`artifacts/eden-apitrace/` (git-ignored); the full 311 MB trace stays on the device.
