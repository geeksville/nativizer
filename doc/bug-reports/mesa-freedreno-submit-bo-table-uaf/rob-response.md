# Response to review: contexts, threading, merging, and a trace

*Answers to the review questions on the proposed
[`0001-freedreno-fix-submit-ring-use-after-free-raced-by-th.patch`](0001-freedreno-fix-submit-ring-use-after-free-raced-by-th.patch).*

Everything below was measured on the reporter's device (Adreno 830, Armada OS, kernel 7.2.6, Mesa
26.3.1 *and* Mesa `main`/27.0.0-devel, Eden Crafters running as a Windows depot through
Proton/arm64ec/FEX). Short answers first, then the longer version with what I think is going on.

## Short answers

| question / idea | answer |
| --- | --- |
| **Are there multiple `pipe_context`s?** | **No.** Exactly **one live context in the game process**. It is re-created during startup (two creations of one context pointer and one of another, matching the window-resize in the game's own log). The only other context on the machine belongs to wine's `explorer.exe`, a **different process**. So "ctx A flushes ctx B's batch" is ruled out inside the game. |
| **More than one thread in a ctx at a time?** | **Not observed.** A per-context in-flight counter (leak-free, see below) logged **zero overlaps** across startup and play. The rule holds as written. |
| **So how does the flush race the draws?** | Because the **teardown is not a recorded tc call**, so the one-thread-at-a-time rule does not cover it. The batch/submit teardown happens on the app thread *directly inside the driver* (`fd_batch_destroy()` -> `cleanup_submit()` -> `fd_submit_del()` -> `fd_submit_sp_destroy()`), and the flush path drops the last reference too (`fd_submit_sp_flush()` -> `flush_deferred_submits()` -> `flush_submit_list()` -> `fd_submit_del()`), while the tc worker is still **draining already-recorded calls** for that same batch. At the fault **no other thread is inside Mesa at all** - the freeing thread had already returned. It is a lifetime bug, not a lock bug. |
| **Batch is 1-shot; submit may outlive the batch** | Agreed, and that part is not the problem. The submit holds the `bo_table`, and the submit does outlive the batch - what is missing is the mirror-image guarantee: nothing keeps the **submit** alive while its **rings** are being walked. The worker dereferences `ring->submit` and then `submit->bo_table`, so the lifetime that has to be pinned is "as long as any ring of this submit can still be walked". |
| **After a flush we should not be recording more draws to it** | I have **not** observed the crash arising from that, and it is not needed to explain the signature (the fault is a walk of a submit that is already *destroyed*, with the freeing thread long gone). I am not claiming it does not happen - a recording is what would show it; see the trace item below. |
| **Rule out submit merging: make `should_defer()` always return false** | **Done - crash unchanged.** Same thread (`gdrv0`), same signature (`ht->table` NULL, fault at `NULL + idx*24 + 4`, same `fd_bo` as the key). Worth noting *why* it survives: the submit **queue** (`flush_deferred_submits()`, `flush_submit_list()`, and the util_queue job that drops the last reference) is a separate mechanism from `should_defer()`'s batching of draw calls into one batch/submit, and it is still there with merging off. So deferral/merging is exonerated, and the "make merging not happen" direction cannot be the fix. |
| **Try apitrace (java + fex)** | **Done, and it worked.** A trace of a failing run is going with this message (trimmed: last 160 frames, 40 899 735 bytes, sha256 `d7d0fb7d…`).  The full 860-frame capture lived in the device's RAM-backed `/tmp` and did not survive a reboot; it is one run to re-capture on request (`trace.md` next to this file has the recipe). Building apitrace for aarch64 was the easy part (container, `-DENABLE_GUI=OFF`, `-DCMAKE_POLICY_VERSION_MINIMUM=3.5`, and it does need its git submodules); the plumbing was preloading the GLX wrapper into the *real* Steam chain, after which the wrapper reports `apitrace: redirecting dlopen("libGL.so.1", ...) from .../armada-proton/files/lib/wine...`. The headline result is in "The apitrace" below, and I think it is the most useful thing in this document: **at the moment it fails the app is doing no resource deletion or blitting at all.** |

## What was measured

### Contexts and threads

`fd_context_init()` and `fd_context_flush()` were instrumented (logging only, no behaviour change) to
record context pointer, tid and flush direction, plus a per-context in-flight counter:

| observation | value |
| --- | --- |
| live `pipe_context`s in the game process | **1** (the same pointer is re-created during startup: 2 creations of one pointer, 1 of another) |
| contexts elsewhere | 1, in wine's `explorer.exe` - a different process, so it cannot share a batch with the game |
| threads flushing that context | **2**: the render/swap thread (2294 flushes in a short session, 9751 in a long one) and the tc worker `gdrv0` (17) |
| simultaneous entries into the context | **0** (in-flight counter; 205 flushes - 191 render thread, 11 worker, 3 other-process) |
| threads inside Mesa at the fault (both cores) | **1** - the worker; every other thread parked outside the driver |

The counter is worth one sentence because the first version of it lied: it was incremented on entry and
decremented on the function's `out:` label, and `fd_context_flush()` has an early `return` that skips
that - so it reported overlaps that were not real. The version the numbers above come from brackets
every exit, including the early return. That is the difference between "measured" and "argued".

So: one context, two threads using it in turn, never at the same time. That is exactly the guarantee
you described, and it holds. The invariant that is broken is elsewhere.

### The fault, and the two sides of it

From two independent cores (the distro build and a local build of the same source; on Mesa `main` the
same signature reproduces):

```
thread          gdrv0 (tc worker, u_threaded_context)
x22 (ht)        submit->bo_table           (non-NULL heap pointer, stale)
x1  = [ht + 8]  ht->table == NULL
ht->size        0x49                       (plausible stale contents)
pc              hash_table_search+0x84  <-  fd_ringbuffer_sp_attach_bo_nonobj+0x94
fault address   NULL + idx*24 + 4          ("entry->present")
key (fd_bo)     0x39b0ad12073615b          (the same in both builds)
```

Both directions of the race were captured with the instrumentation (full all-thread dumps in
`symbolised-stacks-20261216.md`):

* **release**, from the flush path: `fd_submit_sp_flush()` -> `flush_deferred_submits()` ->
  `flush_submit_list()` -> `fd_submit_del()` -> `fd_submit_sp_destroy()`; the same teardown is also
  reached from the app thread's batch destruction (`__fd_batch_destroy_locked()` -> `cleanup_submit()`
  -> `fd_submit_del()`);
* **use**, from a `SwapBuffers` on another thread: `loader_dri3_swap_buffers_msc()` -> `dri_flush()`
  -> `st_context_flush()` -> `tc_flush()` -> `_tc_sync()` -> `tc_batch_execute()` -> `fd_draw_vbo()`
  -> `fd_context_batch_draw()` -> `fd_batch_from_fb()` -> `alloc_batch_locked()` -> `fd_batch_create()`
  -> `fd_ringbuffer_sp_attach_bo_nonobj()`.

The crash cores show the **worker** as the victim of the same mechanism (`#6 tc_batch_execute()` at the
bottom of its stack), so the ordering is "flush/teardown first, worker's recorded calls second" - the
worker is executing work recorded *before* the teardown, not entering the context alongside it.

Over ~2 minutes of the gameplay that crashes: **1302 submit teardowns** and up to **2680 uses** that
address-match a submit destroyed earlier. Treat the second number as an upper bound - the detector
matches the freed pointer, so recycled addresses inflate it - but a couple of pairs were verifiably on
a different thread from the free, and the cores are unambiguous. This is not a rare race.

## The apitrace: what the app is doing when it dies

You suggested this, and it paid off - I have a trace of a failing run.  Capture is entirely host-side:
apitrace's GLX wrapper is preloaded into the **real** Steam chain (`armada-game-launch` ->
`steam-launch-wrapper` -> `reaper SteamLaunch` -> `SteamLinuxRuntime_4-arm64 _v2-entry-point` ->
`armada-proton` -> the game's `java.exe`), and the wrapper reports interposing the host GL load inside the
wine process:

```
apitrace: redirecting dlopen("libGL.so.1", ...) from .../armada-proton/files/lib/wine...
```

The reporter then reproduced the failure (the co-op UI actions) while it was recording, so the trace covers
boot -> asset load -> in-world `Ready.` -> the button presses -> exit: **860 frames, ~555 MB of call data**
(311 MB packed).  You are getting the last 160 frames (40 899 735 bytes, `tail.trace`) - the region around the
failure.  The full capture (860 frames, ~555 MB of call data / 311 MB packed) is gone: it lived in the
device's RAM-backed `/tmp` and did not survive a reboot.  Re-capturing it is one run with the same wrapper,
so say the word - `trace.md` next to this file has the recipe and the hashes.  The trace contains no
account identifiers (checked for SteamID64 and login-name shapes: 0 hits), though it does contain asset
paths and shader sources.

| failure region (last 160 frames) | |
| --- | --- |
| total GL calls | 22 057 (~138/frame) |
| `glBindFramebuffer` | 1 282 |
| `glBufferData` | 424 |
| `glViewport` | 320 |
| `glDrawElementsBaseVertex` | **160 - exactly one draw per frame** |
| `glDeleteTextures`, `glDeleteFramebuffers` | **0** |
| `glBlitFramebuffer`, `glGenerateMipmap`, `glTexSubImage2D`, `glReadPixels` | **0** |

Whole run: 526 frames at 100-199 calls, 178 at 300-399, 111 at 700-799, and four outliers (1 100, 1 900,
8 800, 27 000 calls - presumably asset loading).

### What I think it means

1. **The teardown that races the worker is not the application's own deletes.**  At the moment it dies this
   app is a *light* GL client that is not deleting, blitting, generating mipmaps or reading back anything.
   So whatever reaches `cleanup_submit()` / `fd_submit_del()` while the worker is walking a ring is being
   reached from inside the driver's own machinery - batch-cache recycling, GMEM tile handling, the
   deferred-submit list - not from an app `glDelete*`.  That fits the free stack you saw
   (`... fd_batch_flush <- fd_blit <- tc_batch_execute`, i.e. driver-internal work on the worker).
2. **It explains my failed standalone reproducer, and I now count that as a useful negative.**  The harness
   I wrote drives teardown through aggressive `glDeleteFramebuffers`/`glDeleteTextures`/`glBlitFramebuffer`
   churn - the one teardown source this app does not exercise at the point of failure.  So it was testing a
   path where the lifetime apparently holds: it survives indefinitely (I pushed it to ~200 fps and 2.1M
   draws per run) and, rebuilt under ASAN with freed memory quarantined, it produces **zero reports**.
3. **So I instrumented the internal path, and it has run.**  Given (1), the productive place was the
   *internal* machinery rather than the app: every `fd_submit_del()` is now tagged with the path that
   reached it (msm submit destroy vs batch teardown vs the submit-queue release) and correlated with the
   `USE` events.  The numbers are in "Result: the teardown paths get named" below - they rank those paths,
   and they show that the `USE` counter has been mostly address recycling all along, not stale walks.
4. **Caveats, stated plainly.**  The app *did* fail on the
   traced run: it died right after the same UI actions the reporter uses, and its own log ends at that
   moment ("... joined the server", "... is ready.", then nothing).  What that run did not leave is a
   core - earlier runs of the same failure produced SIGSEGV cores from the game's compat process
   (15:50, 15:55, 16:07 on the day of capture), this one exited without one - which is consistent with the
   tracer perturbing timing enough that the failure took a different route.  So the trace covers the
   failing session; it is the *driver-side* fault that this particular file does not prove.  It is also
   GL-level only: the driver's internal batch/submit churn is invisible in it by construction, which is
   why point (1) is inference from the absence of app-side calls plus the stacks, rather than proof.

#### Result: the teardown paths get named - and the `USE` counter is recycling

Your third point is implemented (`tools/mesa-instrument-teardown-origin.py`: every `fd_submit_del()` is
tagged with the path that reached it, and the tag travels in the existing free log, which already carries
the tid) and has run on the real game.

Asset-loading phase (~1 MB of log), then the whole failing session (8.2 MB, including the failure):

| | asset loading | whole session |
| --- | --- | --- |
| teardowns | `DEL_MSM` 3 399, `DEL_BATCH` 226, `DEL_QUEUE` 1 | `DEL_MSM` 10 251, `DEL_BATCH` 5 306, `DEL_QUEUE` 51 |
| `USE` events | 233, all with a prior DEL of the same submit | 5 305 |
| same / cross-thread | 232 / 1 | 5 304 / 1 |
| gap DEL -> USE | median **1** line | median **1** line (p90 = 1) |

Three things to take from it:

1. **The `USE` counter is address recycling, and now provably so.**  A median gap of one log line means the
   freed submit's address was reallocated *immediately*, so the walk the detector flags is on a *live* object
   that reuses the address - not a stale walk.  That agrees with the ASAN result (zero reports on the
   harness), and it means the "up to 2680 uses" figure in the earlier report must be read as an upper bound
   that is in practice dominated by recycling.
2. **The teardown ranking is `msm submit destroy` > batch teardown > submit queue**, and the submit-queue
   release I emphasised at the start is **0.3%** of teardowns.  The tag over `USE` is mostly `DEL_BATCH`
   (5 258 of 5 305), i.e. it is the batch path's freed submits that get re-used fastest.
3. **This failure was the "exits without a driver fault" kind** (like the traced run): no core, and no
   worker-side walk on a freed submit anywhere in 8.2 MB.  So the *racing* teardown is still not captured -
   the instrumentation is in place and cheap to re-run, but naming the racing path needs a run that actually
   faults (the earlier cores show those happen).  I would rather say that than dress the recycling data up as
   the answer.

#### Follow-up: the path that reaches `fd_batch_destroy()` on the app thread

You asked for the app-thread call stack/path to `fd_batch_destroy()`.  In the source,
`__fd_batch_destroy[_locked]()` has exactly two callers, both inline reference helpers
(`freedreno_batch.h`):

```c
static inline void fd_batch_reference_locked(struct fd_batch **ptr, struct fd_batch *batch)
{
   ...
   if (pipe_reference_described(&(*ptr)->reference, &batch->reference, __fd_batch_describe))
      __fd_batch_destroy_locked(old_batch);
   *ptr = batch;
}
/* same shape in fd_batch_reference() -> __fd_batch_destroy() */
```

so batch destruction is *reference replacement*: it happens when a batch reference is replaced.  On the app
thread, the precise path (and the two places the reference actually gets replaced) is:

```
SwapBuffers -> loader_dri3_swap_buffers_msc() -> dri_flush() -> st_context_flush() -> tc_flush()
  -> _tc_sync() -> tc_batch_execute() -> fd_draw_vbo()
  -> fd_context_batch_draw()                       [freedreno_context.c:403]
        fd_batch_reference(&ctx->batch_nondraw, NULL)   <- drops the non-draw batch's reference
        fd_batch_reference(&ctx->batch, batch)          <- replaces the draw batch (destroys the old one)
  -> fd_batch_from_fb()                            [freedreno_batch_cache.c:567]
        -> batch_from_key() -> fd_batch_create()        (cache lookup/create; evictions destroy here too)
  -> fd_batch_reference[_locked]() -> __fd_batch_destroy[_locked]()
  -> cleanup_submit() -> fd_submit_del() -> fd_submit_sp_destroy()
```

(the frontend half of that chain - `fd_draw_vbo` -> `fd_context_batch_draw` -> `fd_batch_from_fb` -> ... on
the swap thread - is the app-thread stack already in `symbolised-stacks-20261216.md`.)

Measured with the teardown tagging, on the failing session, with thread names from a tid map taken while it
ran:

| freeing thread | walking thread | n | gap median / max | tags |
| --- | --- | --- | --- | --- |
| `java.exe` (app thread) | `java.exe` | 3 686 | 1 / 918 | `DEL_BATCH` 3 655, `DEL_MSM` 31 |
| `java.exe:gdrv0` (tc worker) | `java.exe:gdrv0` | 13 | 1 / 4 264 | `DEL_BATCH` 10, `DEL_MSM` 3 |
| `java.exe:gdrv0` | `java.exe` | 1 | 1 / 1 | `DEL_BATCH` 1 |

So yes - **the app thread really does reach batch destruction**: 3 655 of the 3 714 `DEL_BATCH` events in
that session came from it (`fd_submit_del()` reached via `cleanup_submit()`).  The worker destroys batches
too, just far less often (10 events), which matches the free stack we symbolised earlier.  The
walk-after-free events are once more same-thread with a median gap of one log line - recycling - so this run
did not produce a credible stale walk either.


#### Follow-up: is issue #17138 the same problem?

You pointed at mesa/mesa#17138 ("NULL deref in `fd_pipe_wait_timeout()`", Snapdragon X Elite / Adreno X1-85,
Mesa 26.3.1, a Qt Quick client).  My read: **probably a different bug, but the same *class* - a sibling worth
keeping in view.**

What is the same:

* same Mesa release (26.3.1) and driver family (freedreno/msm), same architecture, and the same "no kernel GPU
  fault, no hangcheck" clean kernel log;
* the *shape* is the same.  Their fault is a small-address read (`si_addr 0x18`) from a driver object whose
  members read as if the memory had been freed and reused: `last_fence` NULL, `fence->fence` NULL,
  `use_fence_fd` 0 - the whole `struct fd_fence` looks zeroed.  That is the same tell-tale we have in
  `submit->bo_table` (`ht->table == NULL`, `ht->size = 0x49`, fault at `NULL + idx*24 + 4`).

What is clearly different:

| | #17138 | this report |
| --- | --- | --- |
| object | a zeroed `struct fd_fence` | a freed `fd_submit`'s `bo_table` |
| thread | the app's render thread (`QSGRenderThread`, inside `QRhi::endFrame()`) | the tc worker `gdrv0` |
| path | a *fence wait*: `fd_pipe_fence_finish()` -> `fd_pipe_wait_timeout()`, after `fence_flush()` returned true | a BO-table walk from recorded calls: `fd_ringbuffer_sp_attach_bo_nonobj()` -> `check_append_bo()` -> `hash_table_search()` |
| display path | Qt RHI over EGL/Wayland | LWJGL/GLX over X11 |

And the patch does not touch their path: it changes `freedreno_ringbuffer{,_sp}.[ch]`, `freedreno_batch.[ch]`
and `freedreno_context.[ch]` only - `freedreno_fence.c` (where `fd_pipe_fence_finish()` lives) is untouched,
and the fence is attached in `fd_submit_sp_flush()`, which the patch leaves alone.  (Verified against the
patch itself: zero references to `freedreno_fence`.)  So I would not expect the fix to make #17138 go away.

Two cheap things would tell them a lot, though - and on the first one I can now report a result rather than
only a suggestion:

1. **`MESA_GLTHREAD=false` / `GALLIUM_THREAD=0` on their side, plus a fence-heavy load.**  If the crash
   disappears with the threaded context gone, the tc path is implicated - this neighbourhood - and the
   instrumentation I used here (`tools/mesa-instrument-teardown-origin.py`, written against 26.3.1) applies to
   their tree as is.  I ran the fence-side version of that experiment here (fence lifecycle tags, including
   their exact precondition) and it came out **negative**: ~4.8M fence creations and waits under ASAN with
   **zero reports**, and 27 289 tagged arrivals at `fd_pipe_wait_timeout` with **zero NULL fences**.  So it is
   cheap to run, but it is not what reproduces their crash - the counts are below.
2. **In their core, print the whole `struct fd_fence` and its neighbouring words.**  `last_fence`, `fence` and
   `use_fence_fd` all reading zero is the signature of a *freed* fence whose memory was reused, rather than a
   fence that was never attached; if the surrounding words look like another driver object (a `fd_submit`, an
   `fd_bo`, a ring), that pins a fence use-after-free and deserves its own report.  One extra thing from my
   run while they are in there: `FENCE-DESTROY` (151 013) outnumbers `FENCE-CREATE` (119 668), so at least one
   creation route does not pass the single `fence_create()` call site I tagged - worth establishing which
   allocation path their core's fence came from before assuming the `fd_submit_sp_flush()` attach path.

**The fence-heavy mode they suggested is now built and has run.**  `repro.c` gained `--fences N` (sync objects
per frame), `--no-fence-waits`
and `--empty-flush N` (flush + finish with nothing newly recorded - the "batch flush that submits nothing"
case), on top of the existing batch/render-target teardown churn.  In a 45 s run against the **ASAN** build
(freed memory quarantined, and the wrapper confirms the runtime was preloaded):

| | |
| --- | --- |
| `glFenceSync` objects created | 279 616 |
| `glClientWaitSync` waits (timeout 0, then 1 ms) | 279 616 |
| empty `glFlush` + `glFinish` cycles | 17 476 |
| ASAN reports | **0** |

So at that scale their path is not reachable in 45 s.  That is not surprising: their rate is 1-2 crashes per
*hour*, so a 45 s run is roughly 1/100th of the mean time to failure.  So I ran it as a soak instead, and I
also built `tools/mesa-instrument-fences.py`, which tags the fence lifecycle into the same log as the submit
FREE/USE/DEL lines: `FENCE-CREATE`, `FENCE-SET` (submit fence attached), `FENCE-DESTROY`, `FENCE-WAIT` and
**`FENCE-WAIT-NULL`** - the last one being the exact precondition of #17138, so a run that reaches the state
which crashes them shows up as a log line instead of a SIGSEGV, and `FENCE-CREATE` without a matching
`FENCE-SET` is their "flushed without a submit fence" hypothesis made countable.

**The 30 minute soak (their workload, ASAN build, freed memory quarantined):**

| | |
| --- | --- |
| duration / result | 1800.0 s, `SURVIVED`, exit 0 |
| frames | 151 453 (84.1 fps) |
| draws / mipmaps / blits | 19 385 984 / 605 812 / 605 811 |
| texture churn cycles | 757 265 |
| fence objects created / waits | **4 846 496 / 4 846 496** |
| empty `glFlush` + `glFinish` cycles | 302 906 |
| ASAN reports | **0** |
| kernel segfault / OOM in the window | none |

That is ~4.8M fence creations and ~4.8M waits at their shape (32 sync objects per frame, 8 flushes per
frame, `--destroy-just-used`, 8 slots), with freed memory quarantined, and it survives.  For scale, the two
45 s runs above are 65-67k waits each - this is ~70x that; at ~1 crash/hour it is still only a few percent
of the mean time to failure, so I am not claiming "ruled out", I am claiming "the failure did not present
itself in 30 minutes of their shape, under ASAN".

**And the precondition itself, counted** (45 s against the fence-instrumented build, so the tags are log
lines rather than an argument):

| tag | count |
| --- | --- |
| `FENCE-CREATE` | 119 668 |
| `FENCE-SET` | 189 709 |
| `FENCE-DESTROY` | 151 013 |
| `FENCE-WAIT` | 27 289 |
| **`FENCE-WAIT-NULL`** | **0** |

So in that run **every wait that reached the pipe-wait line had a non-NULL fence**, and their stated
precondition - "the fence for the currently rendered buffer was flushed without ever getting a submit
fence" - never occurred.  Two caveats I would rather state than bury: the logged waits (27 289) are fewer
than the harness's own wait counter (65 888) because a wait that is already satisfied short-circuits
*before* the line I tag, so read that row as "of the waits that reached `fd_pipe_wait_timeout`, none was
NULL"; and `FENCE-DESTROY` > `FENCE-CREATE` means there is a second fence-creation path I did not tag, so
treat CREATE as a lower bound.  I would still like to see their `struct fd_fence` (item 2 above) - that is
the one piece of evidence this cannot substitute for.

## In depth: what I think is actually wrong

### 1. The missing guarantee is a lifetime, and it is the *rings* that need it

The comment in `check_append_bo()` states the rule the driver is relying on:

> it is legal to use the same bo on different threads for different submits. But it is not legal to use
> the same submit from different threads.

In practice the second half is not enforced by anything - it is *assumed*. The submit's lifetime is
decided by reference accounting that has nothing to do with "am I still being walked":
`fd_submit_sp_destroy()` frees both BO hash tables **and** recycles the ring slab pool on *any*
last-unref, and the last unref arrives from (a) the batch teardown (`cleanup_submit()`) or (b) the
submit-queue job that `fd_submit_sp_flush()` ref'd and `fd_submit_sp_flush_cleanup()` drops from a
util_queue job. Neither of those is a barrier with respect to the tc worker still draining recorded
calls for that batch: they are different queues, and "the driver flush has returned" does not mean "the
tc worker is done with this batch". That is the whole bug in one sentence, I think.

It also explains why the symptom lands in `bo_table`: `fd_ringbuffer_sp_attach_bo_nonobj()` is the
place on the recorded path that reaches back into the submit (`ring->submit` -> `submit->bo_table`), so
it is the first thing to trip once the submit is gone. The **ring** is the object whose use must be
safe, which is why the fix pins the submit from the rings rather than trying to make any particular
teardown path smarter.

### 2. Why "add a lock" is not the fix, and why the fix is additive

If the bug were two threads inside one context, a lock would help. But the counter says they never are,
the fault happens when the *other* thread is not in Mesa at all, and forcing `should_defer()` false -
removing the deferral window entirely - changes nothing. So the fix cannot be "don't merge" and it
cannot be "serialise the context"; what is missing is an owner for the submit that outlives every walk
of its rings, and that owner has to be added **around** the existing release points rather than
replacing them.

I tried the two obvious "move the release" shapes first, and they are informative rather than noise:

* give the *batch* an extra reference to its submit, released in the deferred teardown: hangs on the
  loading screen, then SIGSEGVs, and no submit is ever freed (`FREE` = 0). A driver flush is not a
  barrier with respect to the other queue, so batch-level ownership releases too early - by the time
  the flush job drops its reference, the batch may already have dropped its own, which is exactly the
  failing case we measured;
* hand the flush job's reference over to the batch teardown: crashes with no user action, at
  `flush_deferred_submits+0x130` - *inside* the driver's own submit/flush accounting, whose reference
  drop turns out to be load-bearing.

Both fail elsewhere in the driver, and that is the useful signal: the release points cannot simply be
moved. So the patch defers the batch teardown (goes out of the window in which frontend flushes can
still reference the batch, drained at the top of `fd_context_flush()`) **and** gives the rings a
reference (`fd_submit_ref()` in `fd_submit_sp_new_ringbuffer()`, dropped in
`fd_ringbuffer_sp_destroy()`, with the submit's own `primary`/`suballoc_ring` unpinned just before it
releases them to break the cycle). The second half is what covers the paths a flush cannot bracket, and
it covers *every* last-unref path rather than the two known today. Both halves were verified necessary
on device; each alone still crashes like stock.

### 3. On "we shouldn't be recording more draws to it after a flush"

I am not contradicting that - I simply have not measured it, and this crash does not need it: the
bo-table being searched belongs to a submit whose destruction has already *completed*, on a thread that
has already returned, and the worker's walk comes from calls recorded *before* that teardown. If draws
are also being recorded into a flushed batch, that would be a second, independent bug and worth its own
report. It is the reason I went hunting for a trace: a capture shows *app* behaviour, and everything
above is *driver* behaviour.  (There is one below now - and the app side of that window turns out to be
quiet: no deletes, no blits, one draw per frame.)

### 4. If you would prefer a different shape

Fixing the invariant at the rings is where the worker's dereference is, but "a batch/submit must not be
torn down while its recorded work is outstanding" (a tc-side fence, or quiescing before release) is
defensible too - `symbolised-stacks-20261216.md` gives both ends of the pair. My reason for not doing it
that way is in section 2: the release points are load-bearing, and a frontend-only rule does not bracket
the *async* worker, which is the victim in both cores. I am happy to rework it in whichever direction
you prefer; the facts in this document are independent of the shape.

## Open items (stated rather than hidden)

* **Reclamation under churn.** With the fix in place, frees move to the death of a batch/ring, and in a
  short session the instrumentation recorded `FREE` = 0 during the played part. That is the *expected*
  shape rather than a leak - destruction now happens when a batch (and with it its rings) is finally
  destroyed, and freedreno's batch cache keeps batches around - but it does mean "the deferred submits
  are actually reclaimed" is still a soak, not a redesign. The memory effect I did measure: RSS over a
  ~4 minute instrumented session went 1.47 GB (start) -> 2.68 GB (loading / JIT warm-up) -> 2.27 ->
  1.69 -> **1.41 GB while still running**, then a clean exit and no new core. No monotonic growth.
* **A standalone reproducer: I could not build one, and I think that is itself informative.**  `repro.c` in
  this directory reaches the driver (it prints `freedreno` / `Adreno (TM) 830`), and I pushed it hard in the
  same window as the game - unthrottled, up to 2.1M draws per run, tens of thousands of render-target
  teardowns, and the flush-then-destroy-the-target ordering the stacks suggest - and it never faults.  I then
  rebuilt `libgallium` with ASAN (freed memory quarantined, so a genuine use-after-free cannot pass unseen)
  and ran the same variants against it: **zero ASAN reports**.  The trace above says why: the harness drives
  teardown through `glDelete*`/blit churn, which this app does not do at the point of failure, so it was
  exercising a path where the invariant holds.  (The `malloc(): unaligned tcache chunk detected` abort it
  once tripped belonged to an earlier, wrong-shaped version and also occurred with `GALLIUM_THREAD=0`.)  The
  reproduction remains the game.
* **Mesa `main` is not fixed.** I built `main` (27.0.0-devel, freedreno-only, aarch64) and ran the same
  app with the whole GL stack from that build (verified from `/proc/<pid>/maps`): identical crash,
  identical call site, same `fd_bo` key. So the newer flush serialisation work (`flush_mtx`/`flush_cnd`,
  `fd_submit_sp_flush_execute`, `fence_lock`) is adjacent but does not cover this.
* **`GALLIUM_THREAD=0`** (no worker) and **`MESA_GLTHREAD=false`** (no threaded context) both avoid the
  crash - diagnostic only; with the worker gone the app stalls in the render thread. That is what
  pointed at the worker first.
* **Trace.**  Done - see "The apitrace" above.  The trimmed trace (last 160 frames, 40 899 735 bytes,
  sha256 `d7d0fb7d19623009f626ac1d9d42fab7f62de6be68a795cba16beafe98b1859d`) goes with this message; it is the
  clean, fully parseable artifact.  The original full capture did not survive (device `/tmp`), so I
  re-captured one: **2026-12-18, stock Mesa 26.3.1, 536 766 620 bytes, sha256
  `c2c1309709966ab832e0d424d4781a57f45263a71a89eb0e95372d57d25db4d3`**, with the crash core (`java.exe`,
  SIGSEGV, 17:50:42, `wine-preloader`).  Caveat, stated rather than hidden: a crash truncates the file the
  wrapper is still writing, so the new one is only *partially* parseable - `trim`/`repack` stop with
  "invalid compressed chunk length" and trim emits a 232 KB valid prefix.  Say which you want: the clean
  40.9 MB failure region, or the fresh full session; `trace.md` records both.  It is GL-level only, so it bounds the *application's* contribution; the
  driver-internal submit churn still needs driver-side logging (point 3 above).

## How to reproduce, and disclosure

Everything quoted here is from the reporter's device, and the tooling lives in the reporter's tree:
`tools/mesa-instrument-submit-free.py` (the `FREE`/`USE` logging),
`tools/mesa-instrument-contexts.py` (contexts, threads, the overlap counter),
`tools/mesa-instrument-teardown-origin.py` (tags each `fd_submit_del()` with the internal path that reached
it - the teardown ranking above),
`tools/mesa-instrument-fences.py` (tags the fence lifecycle, including the #17138 precondition
`FENCE-WAIT-NULL` - the counts above; self-contained and idempotent),
`tools/mesa-sym-build.sh` (the symbolised build; takes `GALLIUM_DRIVERS`),
`tools/core-notes-analysis.py` and `tools/mesa-stack-symbolise.py` (cores to named stacks).

