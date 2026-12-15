# freedreno: `submit->bo_table` used from the threaded context while the submit is being destroyed

*SIGSEGV inside `hash_table_search()`, reached from `fd_ringbuffer_sp_attach_bo_nonobj()`,
on the `gdrv0` threaded-context worker; `GALLIUM_THREAD=0` avoids the crash.*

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

## Suggested fix

* Serialise submit teardown against the threaded-context worker: e.g. have the
  worker's pending reloc/attach work complete (or be cancelled) before
  `fd_submit_sp_destroy()` frees the submit, and/or have `pipe->flush()` wait for the
  worker's batch that references that submit.
* If a submit's tables may be touched by a second thread at all, make the attach path
  tolerant (generation counter / detached flag checked *before* touching
  `submit->bo_table`), rather than relying on the "not legal to use the same submit
  from different threads" note in the comment.


## Attachments / references

* Core dump analysis: `doc/plans/eden-fex-crash.md` §15–§17 (this repo).
* Registers, call site, symtab walk and the upstream comparison are reproduced there.
* Mesa main: `src/freedreno/drm/freedreno_ringbuffer_sp.c`,
  `src/gallium/auxiliary/util/u_threaded_context.c:6099`,
  `src/util/hash_table.c:376-400`.
