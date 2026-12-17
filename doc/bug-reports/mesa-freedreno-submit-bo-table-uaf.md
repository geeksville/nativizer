# freedreno: `submit->bo_table` used from the threaded context while the submit is being destroyed

*SIGSEGV inside `hash_table_search()`, reached from `fd_ringbuffer_sp_attach_bo_nonobj()`,
on the `gdrv0` threaded-context worker; `GALLIUM_THREAD=0` avoids the crash.*

> **Companion documents** (in `mesa-freedreno-submit-bo-table-uaf/`):
> [`rob-response.md`](mesa-freedreno-submit-bo-table-uaf/rob-response.md) answers the reviewer's
> questions (how many contexts, threads per context, merging, a trace);
> [`fix-rationale.md`](mesa-freedreno-submit-bo-table-uaf/fix-rationale.md) is the fix rationale plus
> every alternative that was built and measured;
> [`symbolised-stacks-20261216.md`](mesa-freedreno-submit-bo-table-uaf/symbolised-stacks-20261216.md)
> has the all-thread dumps; [`MR-description.md`](mesa-freedreno-submit-bo-table-uaf/MR-description.md)
> is the MR draft, and [`README.md`](mesa-freedreno-submit-bo-table-uaf/README.md) documents the
> standalone reproducer.

 Note:this bug was investigated and proposed fix was substantially aided by AI (deepseek-v4.1-flash) 
 but I'm a 'real' sw-eng and oversaw/directed this investigation over a period of hours today.  
 
 By day I'm a kernel/firmware geek - not a mesa expert so please review with care.  I did read
 the code carefully and LGTM.  It also definitely fixes the bug I saw on my test game.
 I'm happy to engage with any feedback and iterate or send as a PR (instead of a .patch)if that is useful.
 
## Environment

| | |
| --- | --- |
| Mesa | **26.3.1** (`libgallium-26.3.1.so`, BuildID `4ccb520c0e9d991774132f23ee55772e7e25effd`, aarch64) |
| Driver | freedreno / Adreno 830 (Turnip for Vulkan), arm64, 4 KiB pages |
| App | Eden Crafters (Steam appid 2570210, Windows depot via Proton/arm64ec/FEX) — LWJGL 3.3.3, LibGDX 1.12.1 |
| Env | `MESA_SHADER_CACHE_DIR` set; threaded context enabled (default) ⇒ worker thread `gdrv0` exists |
| Kernel/page size | 7.2.6, 4096 |

## Symptom

The process dies with SIGSEGV; no GL error, no Mesa log line. The faulting thread is
Mesa's threaded-context worker (`gdrv0`, created by
`u_threaded_context.c:6099` — `util_queue_init(&tc->queue, "gdrv", …)` plus
`u_queue.c` `"%s%i"`). With `GALLIUM_THREAD=0` the crash never happens (but the app
then stalls in the render thread — see "Notes").

## Evidence

Faulting thread (from a core dump; valid `ht`, NULL table array):

```
x22 (ht)        = 0x0000fffcf400cf60     ; submit->bo_table (a heap pointer, non-NULL)
x1  = [ht + 8]  = 0x0000000000000000     ; ht->table  == NULL
pc              = libgallium+0x64ac84    ; inside hash_table_search()
lr              = libgallium+0xA1BA94    ; return address in the caller
fault address   = 0x4                    ; "entry->present" at ht->table + idx*24 + 4
```

Symbolising `lr` against the same source built with symbols:

```
0x00a1ba00 size=0x25c  fd_ringbuffer_sp_attach_bo_nonobj      (caller, +0x94)
  a1ba7c: bl   _mesa_hash_pointer                          ; hash the fd_bo
  a1ba8c: ldr  x0, [x19, #104]                             ; ht = ring->submit->bo_table
  a1ba90: bl   _mesa_hash_table_search_pre_hashed          ; tail-calls hash_table_search -> fault
```

And the same 16-byte instruction pattern exists uniquely in `libgallium+0x53ae60`
in the released build, resolving to `hash_table_search` via Fedora's debuginfo for
the same version.

## Analysis

`src/freedreno/drm/freedreno_ringbuffer_sp.c`:

```c
static uint32_t
check_append_bo(struct fd_submit_sp *submit, struct fd_bo *bo, bool check)
{
   ...
   /* NOTE: it is legal to use the same bo on different threads for
    * different submits.  But it is not legal to use the same submit
    * from different threads.
    */
   uint32_t idx = READ_ONCE(bo->idx);

   if (unlikely((idx >= submit->nr_bos) || (submit->bos[idx] != bo))) {
      uint32_t hash = _mesa_hash_pointer(bo);
      entry = _mesa_hash_table_search_pre_hashed(submit->bo_table, hash, bo);
      ...
```

```c
fd_ringbuffer_sp_attach_bo_nonobj(struct fd_ringbuffer *ring, struct fd_bo *bo)
{
   struct fd_ringbuffer_sp *fd_ring = to_fd_ringbuffer_sp(ring);
   struct fd_submit_sp *fd_submit = to_fd_submit_sp(fd_ring->u.submit);
   fd_submit_append_bo(fd_submit, bo);
}
```

`fd_submit->bo_table` is created in `fd_submit_sp_new()` (line 469) and destroyed in
`fd_submit_sp_destroy()` (line 437). The crash is consistent with that table being
used **after/while its submit is destroyed** (the struct reads as a plausible but
stale heap chunk: `size = 0x49`, `table = NULL`), and the second thread touching the
submit is Mesa's own threaded-context worker — exactly the case the comment above
declares illegal. `check_append_bo()` itself is reached from the *worker* whenever it
executes a batch that emits relocations (`fd_ringbuffer_sp_emit_reloc_nonobj…`).

## Reproduction

Any GL workload that (a) uses the threaded context and (b) makes the main thread
flush/destroy submits while the worker is emitting relocations. Observed reliably in
Eden Crafters after a few seconds of gameplay (co-op UI interaction makes it
immediate: ~40 s to crash, 5/5 runs, same pc). Minimal-repro candidates for a
standalone test: `vkcube` is not applicable (GL only); a small GL app that
creates/destroys contexts and buffers from two threads while `GALLIUM_THREAD=1`
would be the way to go.

## Upstream status: reproduced on Mesa *main*, so still open

Built today from **Mesa `main`** (`libgallium-27.0.0-devel.so`, freedreno-only,
aarch64, same recipe) and ran the same app with the *whole* GL stack (frontend
`libGL.so.1.2.0` + megadriver) taken from that build — verified from
`/proc/<pid>/maps`. It crashed **identically**:

```
26.3.1 : pc = hash_table_search+0x84  ← fd_ringbuffer_sp_attach_bo_nonobj+0x94
main   : pc = hash_table_search+0x84  ← fd_ringbuffer_sp_attach_bo_nonobj+0x94
both   : x1 = [ht+8] = 0, same fd_bo hash (0x39b0ad12073615b) as the key
```

So this is *not* fixed by main's newer flush serialisation (`flush_mtx`/`flush_cnd`,
`fd_submit_sp_flush_execute`, `fence_lock`) — that work is adjacent (same area:
submit lifetime vs. flush) but does not cover the threaded-context worker using a
submit's `bo_table` while/after that submit is torn down.

> **Update — one earlier finding of this report needs correcting too:** the
> `if (!ht->table) return NULL;` "guard" placed inside `hash_table_search()` is *not*
> a fix (and was not effective in our test build): the argument itself is unusable
> (`ht` valid-looking but stale, `ht->table == NULL`), so the first dereference of
> `ht` inside the function already faults. The fix has to be in the submit/worker
> lifetime, not in the hash-table helper.

## PROOF: the mechanism in one sentence

The submit's destruction is decided by the *submit queue* - `fd_submit_sp_flush()` takes a
reference and `fd_submit_sp_flush_cleanup()` drops it from a util_queue job - while the *draw/tc
queue* still holds recorded work referencing the same submit. So the fix enforces the lifetime at
the objects that other queue walks (the rings), instead of adding a lock: the ring the worker
touches keeps the submit (and its BO hash tables and ring pool) alive, and the batch teardown is
deferred to a driver flush.

## PROOF: it is a use-after-free of the submit, racing the threaded-context worker

Diagnostic builds (env-gated, deliberately leaking — *not* proposed fixes) narrow it
down completely, one click each:

| build | behaviour |
| --- | --- |
| 26.3.1 as shipped | SIGSEGV in `hash_table_search+0x84` ← `fd_ringbuffer_sp_attach_bo_nonobj+0x94` |
| Mesa **main** (27.0.0-devel) | identical crash, identical call site, same `fd_bo` hash |
| `hash_table_search` guard (`if (!ht->table) return NULL;`, *correctly placed*) | crashes **earlier** — the guard itself reads a freed `ht` |
| `FD_KEEP_BO_TABLE=1` (skip `_mesa_hash_table_destroy()` in `fd_submit_sp_destroy`) | **reaches real gameplay** for a couple of seconds, then dies |
| `FD_KEEP_BO_TABLE=1 FD_KEEP_SUBMIT=1` (also skip `fd_submit_del()`, i.e. leak the submit) | **plays properly, no crash at all** |

Closing the chain on the evidence side:

```
call site   freedreno_batch.c:208   fd_submit_del(batch->submit);      (batch teardown)
            -> fd_submit_sp_destroy(): _mesa_hash_table_destroy(bo_table);
                                       _mesa_hash_table_destroy(suballoc_bo_table);
                                       free(fd_submit);
user        fd_ringbuffer_sp_emit_reloc_nonobj_{32,64}()               (on the tc worker)
            -> fd_ringbuffer_sp_attach_bo_nonobj()
            -> check_append_bo() -> _mesa_hash_table_search_pre_hashed(submit->bo_table, ...)
observed    x22 (ht) = stale pointer, x1 = [ht+8] = 0  (table array gone), addr = idx*24+4
```

So the *batch's* submit (and both of its hash tables) is torn down while the
threaded-context worker still has queued calls that emit relocations through that
batch's rings. `GALLIUM_THREAD=0` (no worker, no queued calls) never crashes; with
the worker the teardown must be deferred, not immediate.

## Fix proposal (for upstream)

The cure must stop the *batch teardown* (its rings **and** the submit) from racing
the threaded-context worker that is still executing recorded driver calls for that
batch. Two facts from the tree show it is a teardown race rather than a
submit-vs-rings ordering bug:

* the batch tears down its own rings (`tile_epilogue`/`epilogue`/`tile_loads`/
  `tile_store`, `freedreno_batch.c:188-206`) and only *then* the submit (`:208`), so
  the ring the worker is walking is freed in the same teardown;
  `fd_ringbuffer_sp_attach_bo_nonobj()` asserts the ring is non-object, and
  non-object rings are only ever created from a submit
  (`fd_submit_sp_new_ringbuffer()`), i.e. it is a batch-owned ring;
* leaking the submit *and* the tables (see §"PROOF") removes every crash, while
  leaking only the tables still crashes — i.e. the worker reads `ring->u.submit`
  from freed slab memory and then `submit->bo_table` from freed heap.

### Option A (verified): defer the batch teardown + pin the submit from its rings

Two changes, both needed (see the "Tested on device" section, and
`doc/plans/eden-fex-crash.md` §17.4/§17.5):

1. **Defer the batch teardown to the next driver flush** — `fd_batch_defer_cleanup()`
   queues the batch on `ctx->deferred_batches`, and `fd_batch_flush_deferred()`,
   called at the top of `fd_context_flush()`, runs the `cleanup_submit()` tail. At
   that point every recorded driver call that could still reference the batch has been
   executed: in order on the tc worker, or by `tc_sync()` on the synchronous flush
   path. (Draining via the *frontend* flush from the teardown itself is not an option:
   that path is re-entrant with batch maintenance - `fd_context_flush()` itself drops
   a batch reference - and crashed instantly on device.)
2. **Pin the submit from its rings** — `fd_submit_ref()` in
   `fd_submit_sp_new_ringbuffer()`, dropped in `fd_ringbuffer_sp_destroy()`. This is
   required because `fd_submit_sp_destroy()` runs on *any* last-unref of the submit,
   not only from the batch's `cleanup_submit()`. The submit's own `primary` and
   `suballoc_ring` are unpinned just before it releases them, which breaks the
   reference cycle.

Pros: covers the whole class (rings, BO arrays, ring slab pool, both hash tables), uses
no tc token/fence machinery, and is exactly what the device A/B validated (each half
alone was verified insufficient).
Cons: a batch's rings/submit are held until the next flush (bounded, one frame), and it
touches a hot ownership path.

### Option B (hardening, not a cure): refcount the submit for its rings

Take `fd_submit_ref()` in `fd_submit_sp_new_ringbuffer()` and drop it in
`fd_ringbuffer_sp_destroy()` (non-object branch), so the documented invariant ("all
ringbuffer's create from the submit should be unref'd before destroying the submit",
`freedreno_ringbuffer.h`) is enforced instead of trusted. Wrinkle:
`fd_submit_suballoc_ring_bo()` takes a ref on the submit's own suballoc ring
(`freedreno_ringbuffer_sp.c:151`), so this becomes a reference cycle unless that
ring is excluded or the cycle is broken.

Pros: ~5 lines, self-contained in `src/freedreno/drm/`, atomic refcount already
exists (`fd_submit_ref`/`fd_submit_del`), zero runtime cost, no cross-subsystem
design.
Cons: it does **not** fix the crash above — the ring is freed in the same teardown,
so the stale `ring->u.submit` read still happens on freed slab memory; it only
reorders the submit's free by a few instructions. Upstream would likely ask for
Option A regardless.

### Option C (diagnostic only): leak the submit

Postponing the table destroys / `free(fd_submit)` until the flush queue drains is
what our diagnostic build does (env-gated). It removes every crash, which is what
points at a deferral as the right shape — but it is a leak, not a fix.

### Tested on device (2026-12-15) - **RESOLVED**: deferral **+** ring-pinned submit

The *combination* fixes it. With both mechanisms applied and the diagnostics off, the
game ran **127 measurement samples (~2 minutes) of co-op gameplay with no crash and no
new core dump** - while 6 minutes earlier (only the deferral in place) the same action
crashed like the stock driver, and with no fix at all it crashed immediately.

Patch record: `tools/mesa-fix-teardown-defer.py` (1) + `tools/mesa-fix-submit-pin.py`
(2), write-up `doc/plans/eden-fex-crash.md` §17.5.

* **drain at teardown via the frontend flush**: rejected immediately - the teardown
  path is re-entrant with batch maintenance (`fd_context_flush()` itself drops a batch
  reference), producing an instant GLFW/GL `failed to clear current context` error and
  an early crash.
* **defer the batch's `cleanup_submit()` to the next driver flush** (new
  `fd_batch::deferred_node` queue + drain at the top of `fd_context_flush()`): builds
  clean, runs, and **still crashes exactly like the stock driver** at the same action.

Reason: deferring the *batch's* teardown only postpones the explicit
`fd_ringbuffer_del()` / `fd_submit_del()` calls. `fd_submit_sp_destroy()` - which
recycles the submit's ring slab pool and frees **both** of its hash tables - runs on
*any* last-unref of the submit, so the rings can still be handed back and the tables
freed while the worker is using them. The fix therefore needs **both**:

1. the deferred `cleanup_submit()` (frees happen at a driver flush, after every
   recorded call that can touch the batch), **and**
2. a reference from each ring to its submit (`fd_submit_ref()` in
   `fd_submit_sp_new_ringbuffer()`, dropped in `fd_ringbuffer_sp_destroy()`), so a live
   ring keeps the submit - and its tables - alive. Exclude `FD_RINGBUFFER_STREAMING`
   (the submit's own suballoc ring, which `fd_submit_suballoc_ring_bo()` already refs
   back) or the pair becomes a reference cycle.

The two diagnostic leaks remain the A/B control
(`doc/plans/eden-fex-crash.md` §17.2/§17.4).

## Artifacts for the report / MR

* **Fix, as a commit**: `artifacts/mesa` — a `--depth 1` clone of
  `https://gitlab.freedesktop.org/mesa/mesa.git` (default branch `main`,
  git-ignored), branch `freedreno/defer-submit-teardown`, commit `f97e74e`
  ("freedreno: fix submit/ring use-after-free raced by the threaded context",
  7 files, +135/-26). Regenerate from a pristine tree with
  `tools/mesa-fix-teardown-defer.py` + `tools/mesa-fix-submit-pin.py`.
* **Reproducer + MR draft + patch**:
  `doc/bug-reports/mesa-freedreno-submit-bo-table-uaf/` — `repro.c`, `build.sh`,
  `run.sh`, `README.md`, `MR-description.md`, `0001-*.patch`. The harness builds
  (Fedora 44 container: `gcc + mesa-libEGL-devel + mesa-libGLES-devel`) and runs on
  the device, and it provably reaches the driver (`GL_VENDOR=freedreno`,
  `GL_RENDERER=Adreno (TM) 830`, `OpenGL ES 3.2 Mesa 26.3.1`), but it does **not**
  reproduce this crash: plain render-target churn survived 16.3M iterations, and
  adding real texture uploads + stream-buffer churn trips a
  `malloc(): unaligned tcache chunk detected` abort (`exit=134`) that *also* happens
  with `GALLIUM_THREAD=0` and *not* on llvmpipe - i.e. a different (freedreno)
  symptom, recorded as a second observation. The verified reproduction remains the
  game plus the leak diagnostics below.
* **All-thread dump at the crash, symbolised** (2026-12-16):
  [`symbolised-stacks-20261216.md`](mesa-freedreno-submit-bo-table-uaf/symbolised-stacks-20261216.md) —
  registers and PCs of **all threads** from *complete* cores taken at the faulting instruction (not
  samples), the faulting worker's call chain **with function names**, the per-thread table, and the
  full eu-stack output. Written as the reply to the upstream question *"how does the flush end up
  racing with draws / attach the call stacks of all the threads"*: the worker is inside
  `tc_batch_execute()` → `fd_draw_vbo()` → `batch_draw_tracking()` →
  `fd_batch_resource_read_slowpath()` → `fd_ringbuffer_sp_attach_bo_nonobj()` → `hash_table_search()`
  on a submit the app thread has already destroyed, and no other thread was in Mesa at the fault.
* **Where to file** (verified): issues and merge requests both live on
  freedesktop GitLab — `https://gitlab.freedesktop.org/mesa/mesa/-/issues` and
  `https://gitlab.freedesktop.org/mesa/mesa/-/merge_requests`; the repo answers
  `git ls-remote` with `refs/heads/main`. Mesa's patch rules
  (`docs.mesa3d.org/submittingpatches.html`) require human-authored text and
  disclosure when AI tooling was involved, plus the `Closes:` / `Part-of:`
  trailers.

The two diagnostic patches are kept in this repo as the A/B control
(`doc/plans/eden-fex-crash.md` §17.2) together with the build recipe
(`tools/mesa-fix-build.sh`), so the change can be coded and tested on the device in
minutes.



## Attachments / references

* Core dump analysis: `doc/plans/eden-fex-crash.md` §15–§17 (this repo).
* Registers, call site, symtab walk and the upstream comparison are reproduced there.
* Mesa main: `src/freedreno/drm/freedreno_ringbuffer_sp.c`,
  `src/gallium/auxiliary/util/u_threaded_context.c:6099`,
  `src/util/hash_table.c:376-400`.
