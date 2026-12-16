# Merge request draft — adapt the prose to your own words before submitting

Mesa requires human-authored text and disclosure when AI tooling was involved
(see docs.mesa3d.org/submittingpatches.html); this is a starting point, not
something to paste verbatim.

**Title:** `freedreno: fix submit/ring use-after-free raced by the threaded context`

**Body:**

An ARM64 handset (Adreno 830, Armada OS, Mesa 26.3.1 and main) running a
Java/OpenGL game through the threaded context crashes within seconds of loading
new assets, always with the same backtrace:

```
#0 hash_table_search()
#1 _mesa_hash_table_search_pre_hashed()
#2 check_append_bo()
#3 fd_ringbuffer_sp_attach_bo_nonobj()
```

on the `gdrv0` thread (the `u_threaded_context` worker).  The hash table belongs
to an `fd_submit` that is already gone: the application thread tears a batch
down (`__fd_batch_destroy_locked()` -> `cleanup_submit()` -> `fd_submit_del()`)
while the worker still emits relocations through that submit's rings.

`fd_submit_sp_destroy()` frees the submit's two BO hash tables *and* recycles its
ring slab pool on *any* last-unref of the submit, so pinning the submit from its
rings is required - deferring the batch teardown alone is not enough, and
refcount alone is not enough either, because the rings themselves are freed in
that same teardown.  The patch therefore does both, and unpins the submit's own
primary/suballoc rings to break the resulting reference cycle.

**Testing (on device):**

| build | result |
| --- | --- |
| 26.3.1 as shipped / mesa main | crash in `hash_table_search()` on `gdrv0` |
| deferral only (first half) | crash, same place |
| ring-pinning only (second half) | still crashes |
| both halves (this MR) | 127 samples (~2 min) of co-op gameplay, no crash, no new core dump |
| leak the submit (diagnostic, not shippable) | no crash - this is what pinned the mechanism |

Bracketing: `GALLIUM_THREAD=0` (no worker) or `MESA_GLTHREAD=false` (no threaded
context) also avoid the crash, which is why the threaded path is the suspect.

A standalone stress reproducer is attached (`repro.c`). It provably reaches the
driver on the reporter's device - it prints `freedreno` / `Adreno (TM) 830` - but it
does **not** reproduce this crash: plain render-target churn survives, and adding
real texture uploads + stream-buffer churn trips an unrelated
`malloc(): unaligned tcache chunk detected` abort that also occurs with
`GALLIUM_THREAD=0`. The reproduction here is therefore the game (Eden Crafters)
together with the leak/AB diagnostics described above, not the harness.

**Disclosure:** the crash analysis and the first draft of this change came out of
a session with an AI coding assistant; I reviewed, built and tested every line on
the hardware above and I am the author of the submitted text.

**TODO before submitting:**

* file the issue and add `Closes: <issue URL>`
* add `Part-of: <MR URL>` to the commit message
* consider `cc: mesa-stable` (long-standing bug; no `Fixes:` commit identified)

## Tested alternatives and one open item

See `fix-rationale.md` for the full rationale. In short, the two halves of this patch were each
verified to be necessary on device (deferral only: still crashes; ring pin only: still crashes), and
three alternatives were implemented and measured before settling on this shape:

* refusing to free the submit at all removes the crash - that is what proved the failure is a
  lifetime/timing problem, but it is a leak, not a fix;
* giving the *batch* an extra reference to its submit (released in the deferred teardown) hangs on
  load and then crashes differently, and no submit is ever freed - a driver flush is not a barrier
  with respect to the other queue, so batch-level ownership releases too early;
* the `tc_unflushed_batch_token` + `threaded_context_flush()` route is re-entrant with batch
  maintenance from the teardown path (instant `failed to clear current context`) and risks a
  deadlock against the worker.

Open item, stated rather than hidden: with this patch the submit's destruction moves to the death of
its rings, and in a short session the instrumentation recorded *no* submit teardowns at all. That is
consistent with the fix, but it means the bounded-memory claim still needs a longer soak with RSS
monitoring to confirm the deferred submits are actually reclaimed.
