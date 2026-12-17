# Fix rationale: why the ring owns the submit, and what else was tried

*Reply to the review question on the fix in `0001-freedreno-fix-submit-ring-use-after-free-raced-by-th.patch`.*

## TL;DR

The crash is a **lifetime** bug, not a lock bug: the tc worker walks a ring
(`fd_ringbuffer_sp_attach_bo_nonobj` -> `check_append_bo(submit->bo_table)` -> `hash_table_search`),
and the submit that owns that bo-table (plus its ring slab pool) is destroyed by the
*submit-queue* side - `fd_submit_sp_flush()` takes a ref and
`fd_submit_sp_flush_cleanup()` drops it from a util_queue job - while the tc worker still has
recorded calls for that batch. TC's one-thread-in-a-`pipe_context` rule is not violated anywhere;
that is why the use-after-free is a symptom.

In one sentence for a reviewer: *the submit's destruction is decided by the submit queue
(`fd_submit_sp_flush()` takes a reference, `fd_submit_sp_flush_cleanup()` drops it from a util_queue
job) while the draw/tc queue still holds recorded work referencing the same submit - so the fix
enforces the lifetime at the objects that other queue walks (the rings), rather than adding a lock.*

So the fix enforces the lifetime invariant the comment in `check_append_bo()` already states
("it is not legal to use the same submit from different threads"):

1. **defer the batch teardown** (`cleanup_submit()`: rings, subpasses, submit, free) to the next
   driver flush, drained at the top of `fd_context_flush()` - by then every recorded driver call
   that could reference that batch has executed;
2. **every ringbuffer pins its submit** for the ring's lifetime
   (`fd_submit_sp_new_ringbuffer()` takes `fd_submit_ref()`, `fd_ringbuffer_sp_destroy()` drops it),
   with the submit's own `primary`/`suballoc_ring` unpinned just before it releases them to break
   the reference cycle.

Both halves are needed: either alone still crashes on device (see below).

The patch under review is `0001-freedreno-fix-submit-ring-use-after-free-raced-by-th.patch`
(sha256 `a98bb9fc23eaa705acc082c8cc869b55abc1da9643dc8973776cccf237720061`, branch
`freedreno/defer-submit-teardown`, commit `f97e74e`, 7 files, +135/-26; verified to reverse-apply
exactly onto that commit).

## Evidence that it is lifetime, not a lock

* crash cores (two independent runs, distro build and a local build of the same source): the only
  thread inside Mesa at the fault is the tc worker, in `hash_table_search()`, with `ht->table` NULL
  and `ht->size` `0x49`; every other thread is parked outside Mesa - i.e. the freeing thread had
  *already returned*;
* full named stacks of both sides (see `symbolised-stacks-20261216.md`): the release arrives from the
  flush path (`fd_submit_sp_flush()` -> `flush_deferred_submits()` -> `flush_submit_list()` ->
  `fd_submit_del()` -> `fd_submit_sp_destroy()`) and the use arrives from a SwapBuffers on another
  thread (`loader_dri3_swap_buffers_msc()` -> `dri_flush()` -> `tc_flush()` -> `_tc_sync()` ->
  `tc_batch_execute()` -> `fd_draw_vbo()` -> ... -> `fd_ringbuffer_sp_attach_bo_nonobj()`);
* instrumented build (logging only, no behaviour change; same gameplay, ~2 minutes): 1302 submit
  teardowns, and up to 2680 uses that *address-match* a submit destroyed earlier. Treat the second
  number as an upper bound - the detector matches on the freed pointer, so recycled addresses inflate
  it - but a couple of pairs were verifiably on a *different* thread than the free (quoted below) and
  the crash cores are unambiguous. The point stands that this is not a one-in-a-million race:
  teardowns and cross-thread uses of the same submit happen continuously.

## Alternatives tested on device (and why they were rejected)

| variant | result |
| --- | --- |
| 26.3.1 as shipped | crashes in `hash_table_search` on the worker, 5/5 |
| Mesa `main` (27.0.0-devel) | identical crash, identical call site |
| defer the batch teardown only | builds and runs, **still crashes** like stock |
| pin the submit from the rings only | builds and runs, **still crashes** like stock |
| **deferred teardown + ring-pinned submit (this patch)** | **fixed**: 127 samples of co-op gameplay, no crash, no core; re-validated later with the instrumentation in place (no crash, `USE` events = 0) |
| never free the submit at all (leaky control) | survives - this is what proved the *timing* hypothesis, but it is a leak, not a fix |
| give the batch an extra submit ref, released in the deferred teardown | **implementation failed**: hangs on the loading screen, then SIGSEGV, and no submit is ever freed (`FREE` = 0) |
| hand the flush job's reference over to the batch teardown (pristine driver + `fd_submit_sp_release_flush_ref()`) | **implementation failed**: crashes with no user action, at `flush_deferred_submits+0x130` - i.e. *inside* the driver's own submit/flush accounting, whose reference drop turns out to be load-bearing |
| `should_defer()` forced to return `false` (no submit merging/deferral at all) | **crash unchanged**: the same thread (`gdrv0`), the same signature (`ht->table` NULL, fault at `NULL + idx*24 + 4`). So merging/deferral is *not* involved - the lifetime gap exists without any merging |
| `tc_unflushed_batch_token` + `threaded_context_flush()` from the teardown | **rejected**: draining through the frontend flush from the teardown itself is re-entrant with batch maintenance - instant `failed to clear current context` and an early crash on device; waiting for the worker while holding the context locks is a deadlock hazard |

## Contexts and threads, measured

Asked by the mesa dev, so it is measured rather than assumed: `fd_context_init()` and
`fd_context_flush()` were instrumented with thread ids (the logger is `tools/mesa-instrument-contexts.py`,
run via `tools/eden-ctx-run.sh`; a run also had `should_defer()` forced false to rule merging out).

* **There is one live `pipe_context` in the game process.** It is *re-created* during startup - two
  creations of one context pointer and one of another, matching the window resize in the game's own
  log. The only other context on the machine belongs to wine's `explorer.exe` (a different process),
  so "context A flushing context B's batch" inside the game is ruled out;
* that single context is flushed by **two different threads**: the render thread (2294-9751 flushes
  depending on session length) and the **tc worker `gdrv0`** (17). So the one-thread-at-a-time rule
  holds as turn-taking between the threads, but a submit's *lifetime* spans those turns - the app
  thread's flush path can destroy a submit whose recorded work the worker has not executed yet, which
  is exactly the gap this patch closes;
* in every crash core the faulting thread is the **tc worker**, and the last driver call logged before
  the fault is a flush by that same worker;
* mutual exclusion was then **measured** rather than argued: a per-context in-flight counter (made
  leak-free - it brackets every exit, including the function's early `return`) logged **zero
  `CTXOVERLAP` events** across startup and play (205 flushes: 191 on the render thread, 11 on the
  worker). So the one-thread-at-a-time rule is respected, and the violated invariant is the submit's
  *lifetime*. Consistent with that, this patch adds **no locking** and removes the crash - a
  two-threads-at-once violation would still crash with it;
* the gallium `trace` driver route is **not available in this Mesa release**: `tools/mesa-sym-build.sh`
  takes `GALLIUM_DRIVERS` and now always reconfigures (needed, because a changed driver list otherwise
  never reaches meson), and `GALLIUM_DRIVERS=freedreno,trace` is then correctly refused with
  `Value "trace" for option "gallium-drivers" is not in allowed choices: "all, auto, asahi, crocus,
  d3d12, ethosu, etnaviv, freedreno, i915, iris, lima, llvmpipe, nouveau, panfrost, r300, r600,
  radeonsi, rocket, softpipe, svga, tegra, v3d, vc4, virgl, zink"` - the driver was removed upstream,
  so a gallium-trace capture would need a different Mesa version or out-of-driver plumbing (apitrace).
  The in-driver logging used above is the nearest equivalent available here.

## Where the fix belongs (what the alternatives tell us)

Both "let the batch own the submit" attempts failed *elsewhere in the driver* - a hang, then a crash
inside `flush_deferred_submits()`. That is informative rather than noise: the release points in the
flush path cannot simply be moved, because the device's submit/fence accounting depends on them.

So the fix has to **add** an owner for the submit - the rings the tc worker walks - and leave every
existing release point exactly where it is. That is what this patch does, and it is why it is
additive and small.

A caller-side rule at SwapBuffers cannot express the same thing: the victim in the crash cores is
usually the *async* tc worker, which no frontend call brackets, and the same signature appeared from
two unrelated game triggers (asset loading and a co-op action). A frontend/tc-side fence over the
batch remains conceptually possible, but it would still have to leave the driver's release points
untouched, so it would be a much larger change for the same guarantee.


The object the worker dereferences on the racy path is the **ring**: `ring->submit` and then
`submit->bo_table`. Tying the submit's lifetime to the ring ties it exactly to the object whose use
must be safe, and it covers *every* last-unref path (the batch teardown, the flush queue job, any
future one) rather than the two that are known today. Batch-level ownership cannot express it: by
the time the flush job drops its reference the batch may already have released its own - which is
precisely the failing case we measured.

## Cost, and one open item

* frees are delayed by at most one flush (bounded), and the extra cost is one atomic ref/deref per
  ring create/destroy - the same order as the refcounting already done on that path;
* the memory effect was **measured on the fixed build** (instrumented, so the counters are live) over
  a ~4 minute session, sampling RSS every 20 s: 1.47 GB (start) -> 2.68 GB (loading / JIT warm-up) ->
  2.27 -> 1.69 -> **1.41 GB while still running**, and the session then ended with a clean exit and no
  new core. So RSS comes back down on its own - no monotonic growth, and no sign of unbounded growth
  from the deferred free;
* the counters showed `FREE = 0` for that whole session, including the played part. That is the
  *expected* shape rather than a leak - destruction now happens when a batch (and with it its rings)
  is finally destroyed, and freedreno's batch cache keeps batches around - but it does mean the
  reclamation-under-churn case (playing for minutes, moving between areas, forcing batch-cache
  evictions) is the one measurement still outstanding. The instrumented build, `FD_FREE_LOG` and the
  1 Hz RSS in the measurement report make that a soak run, not a redesign.

## Reproducing the measurements

* instrumented build: `tools/mesa-instrument-submit-free.py` (logs `FREE`/`USE` events with
  backtraces; diagnostic only), built with `tools/mesa-sym-build.sh`;
* run: stock launch env with `FD_FREE_LOG=/path/to/fd-free.log` and the local build first on
  `LD_LIBRARY_PATH` (`tools/eden-sym-launch.sh`);
* symbolising: `tools/core-notes-analysis.py` and `tools/mesa-stack-symbolise.py` over a core's notes
  and the build's `nm` output.
