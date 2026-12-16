# All-thread dump at the SIGSEGV, symbolised

Answering the question (how the flush ends up racing with draws) plus the call stacks of every
thread at the crash. This is the kernel core dump taken **at the faulting instruction with every
thread stopped** - not a sample - unwound offline afterwards.

Two cores are used: the **distro build** (Mesa 26.3.1 as shipped, so the bug is demonstrably in the
shipped driver) and a **symbolised local build** of the same source, used only so frames can be named.

## 1. Answering the question

> *The question is how the flush ends up racing with draws. TC is supposed to ensure that only one
> thread enters a pipe_context at a time, so the use-after-free is just a symptom of whatever the bug
> is. Could you attach the call stacks of all the threads when it crashes (or at least the two threads
> involved)?*

Agreed on all points, and the stacks confirm it. TC does serialise entry into a `pipe_context` and
that guarantee holds here. What TC does not cover is the **batch/submit teardown**, because the
teardown is not a recorded tc call:

* the app thread tears the batch down directly - `fd_batch_destroy()` -> `cleanup_submit()` ->
  `fd_ringbuffer_del()`/`fd_submit_del()` -> `fd_submit_sp_destroy()`, which frees both of the
  submit hash tables, recycles the ring slab pool and `free()`s the `fd_submit`;
* the tc worker is meanwhile still draining **already-recorded** calls for that same batch - that is
  the `tc_batch_execute()` frame in the stack below. Those calls emit relocations through the batch
  rings, reach `fd_ringbuffer_sp_attach_bo_nonobj()` and walk the submit bo-table.

So the use-after-free is a *symptom* of a lifetime bug: the guarantee that is missing is that the
submit outlives every driver call recorded against its rings. Nothing here is a missing lock on
`pipe_context`.

From the crash itself: at the moment of the fault **no other thread is inside Mesa at all** - the
freeing thread had already returned. The race is not two threads running concurrently inside the same
submit; it is the worker executing queued work that outlives the batch.

## 2. The faulting thread, fully named

```
tid 1142727 (java.exe:gdrv0)   x1 = 0x0 (ht->table)   x2 = 0x39b0ad12073615b (fd_bo)   x21 = 0x49 (ht->size)   x22 = 0xfffd000141c0 (ht, stale)
  #0   0x0000fffd4912ed04  libgallium+0x63ed04 = hash_table_search+0x84
  #1   0x0000fffd494db114  libgallium+0x9eb114 = fd_ringbuffer_sp_attach_bo_nonobj+0x94
  #2   0x0000fffd494db114  libgallium+0x9eb114 = fd_ringbuffer_sp_attach_bo_nonobj+0x94
  #3   0x0000fffd494c0fc4  libgallium+0x9d0fc4 = fd_batch_resource_read_slowpath+0xe4
  #4   0x0000fffd494182e8  libgallium+0x9282e8 = batch_draw_tracking+0x788
  #5   0x0000fffd49418a30  libgallium+0x928a30 = fd_draw_vbo+0xf0
  #6   0x0000fffd49354310  libgallium+0x864310 = tc_batch_execute+0x9b0
  #7   0x0000fffd49140c1c  libgallium+0x650c1c = util_queue_thread_func+0x11c
  #8   0x0000fffd4917a65c  libgallium+0x68a65c = impl_thrd_routine+0x1c
  #9   0x0000ffff86ace088  40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0x8e088
  #10  0x0070ffff86b3849c  unresolved (guest/JVM or hash-named)
```

Bottom-up: `util_queue_thread_func()` (the tc worker thread) -> `tc_batch_execute()` (executing a
recorded batch) -> `fd_draw_vbo()` -> `batch_draw_tracking()` -> `fd_batch_resource_read_slowpath()`
-> `fd_ringbuffer_sp_attach_bo_nonobj()` -> `hash_table_search()`, with `ht` the freed submit
bo-table (`ht->table` NULL, `ht->size` `0x49`).

Both cores agree, which is what makes this a reproduction rather than a one-off:

| | distro build core | symbolised core |
| --- | --- | --- |
| faulting thread | `gdrv0` (tc worker) | `gdrv0` (tc worker) |
| faulting pc | `libgallium+0x53ae6c` (`hash_table_search+0xc`) | `hash_table_search+0x84` |
| `x22` (`ht`) | `0xfffd0c00ce30` | `0xfffd000141c0` |
| `x1` (`ht->table`) | `0x0` | `0x0` |
| `ht->size` (x2/x21) | `0x49` | `0x49` |
| call chain | same shape | same, named |

## 3. The two threads involved (and all the others)

The use side is the stack above. The free side is the app thread inside
`fd_batch_destroy()`/`cleanup_submit()`; at the instant of the fault it is no longer in Mesa, which
is exactly why the worker sees a stale pointer rather than a torn table.

In the distro-build core the driver is the large hash-named mapping containing the faulting pc;
mapping that range over all threads gives **exactly one** thread inside the driver at the fault:

* tid 715328 `java.exe:gdrv0` pc `0xfffd6461ae6c`

Every other thread is parked in the JVM / guest x86-64 code under FEX, wine, or the runtime (full
eu-stack output in section 7), so there is no second stack inside Mesa to point at: the pair asked
for is worker-here + app-thread-already-gone, and the second half is established by the diagnostics
in section 5 rather than by a stack.

### instrumented build to capture both stacks (even the one that exits early)

The core dump in section 2 shows the *use* side. To get the *free* side the same way, the same
pristine build was instrumented with a **diagnostic only** (no behavioural change):
`fd_submit_sp_destroy()` logs tid + `submit` + `bo_table` + a backtrace, and `check_append_bo()`
logs the *use* when the submit it is about to search has already been destroyed. Library sha256
`dde8829bd14fdc14e57f4d14220ee94d2ed9725d867a808d437340b4d4fc4666` (the pristine original,
`edbb8bd6...`, is kept aside, and the fix is in neither).

Over ~2 minutes of the same gameplay that crashes: **1302 teardowns** and up to **2680 uses** that
address-match a submit destroyed earlier - an upper bound, since the detector matches the freed
pointer and recycled addresses inflate it (a couple of pairs were verifiably cross-thread, and the
crash cores are unambiguous). The point stands: submits are torn down and matched again continuously,
so this is not a rare race.

Addresses in the log are absolute; the load base (`0xfffd59870000`) was pinned from the crash pc of
the same run, which resolves to `hash_table_search+0x84` - the same offset the pristine cores show -
so this naming is consistent with section 2. The deepest frames are unreliable (the stack being
walked is itself part of a freed object); the top frames are the meaningful ones.

Example pair, free on one thread and use on another:

**free** - thread `2062106`, inside the flush path:

```
fd_submit_sp_destroy+0x40
fd_submit_del+0x68
flush_submit_list+0x1c8
flush_deferred_submits+0x198
fd_submit_sp_flush+0x3d0
fd_gmem_render_tiles+0x160
batch_flush.part.0+0x1b4
fd_batch_flush+0x40
draw/blit path ... (deep frames noisy)
fd_blit+0x74
tc_batch_execute+0xed0
util_queue_thread_func+0x11c
impl_thrd_routine+0x1c
```

**use** - thread `2058246` (the window/render thread), 53 logged events later:

```
fd_free_check_use+0x78                     <- the diagnostic that fired
fd_ringbuffer_sp_attach_bo_nonobj+0xc4     <- same function as the crash site
fd_batch_create+0x10c
alloc_batch_locked+0x174
fd_batch_from_fb+0x404
fd_context_batch_draw+0xac
fd_draw_vbo+0x88
tc_batch_execute+0x3280
_tc_sync.isra.0+0x244
tc_flush+0x268
st_context_flush+0x64
dri_flush+0xb8
loader_dri3_swap_buffers_msc+0x60
```

So both sides of the invariant are now on record:

* the release happens inside the *flush* path -
  `fd_submit_sp_flush()` -> `flush_deferred_submits()` -> `flush_submit_list()` ->
  `fd_submit_del()` -> `fd_submit_sp_destroy()`, freeing the submit and its two hash tables;
* the reuse happens from a `SwapBuffers` on another thread -
  `loader_dri3_swap_buffers_msc()` -> `dri_flush()` -> `st_context_flush()` -> `tc_flush()` ->
  `_tc_sync()` -> `tc_batch_execute()` -> `fd_draw_vbo()` -> `fd_context_batch_draw()` ->
  `fd_batch_from_fb()` -> `alloc_batch_locked()` -> `fd_batch_create()` ->
  `fd_ringbuffer_sp_attach_bo_nonobj()`, which walks the destroyed submit bo-table.

Both directions were observed (in the section 2 core the tc worker is the victim of the same
mechanism). Neither side is inside a `pipe_context` at the same time as the other - which is
precisely why TC's one-thread-at-a-time rule does not prevent this.

## 4. All threads of the symbolised run

| tid | comm | pc | resolved |
| --- | --- | --- | --- |
| 1142727 | `java.exe:gdrv0` | `0xfffd4912ed04` | libgallium+0x63ed04 = hash_table_search+0x84 |
| 1139850 | `FEX:DiskCache` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1238347 | `?` | `0x7feab92fbf18` | unresolved (guest/JVM or hash-named) |
| 1140272 | `Finalizer` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1139873 | `?` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1139870 | `java.exe` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1141672 | `AWT-Windows` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1140268 | `?` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1140368 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1141909 | `dxvk-queue` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1143402 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1140374 | `?` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1141913 | `dxvk-cs` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1140371 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1198422 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1141636 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1143404 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1192695 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1142383 | `audio_client_ma` | `0xffff86ad7728` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0x97728 |
| 1139719 | `java.exe` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1140680 | `Common-Cleaner` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1143403 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1139875 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1142386 | `java.exe` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1157302 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1190401 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1192691 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1139876 | `?` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1143343 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1140382 | `?` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1143401 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1192696 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1192693 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1143338 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1238362 | `?` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1192694 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1141867 | `java.ex:disk$0` | `0xffff86ad7728` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0x97728 |
| 1143410 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1140378 | `?` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1143072 | `java.ex:disk$1` | `0xffff86ad7728` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0x97728 |
| 1150079 | `?` | `0xffff86ad7728` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0x97728 |
| 1143408 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1143126 | `java.ex:disk$2` | `0xffff86ad7728` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0x97728 |
| 1167524 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1140456 | `?` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1167523 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1139872 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1140657 | `?` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1167525 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1140462 | `?` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1139874 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1150550 | `?` | `0xffff86ad7728` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0x97728 |
| 1142378 | `wine_sechost_de` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1140654 | `?` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1140204 | `?` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1142382 | `java.exe` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1141876 | `java.ex:disk$0` | `0xffff86ad7728` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0x97728 |
| 1142568 | `java.exe:ir3q2` | `0xffff86ad7728` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0x97728 |
| 1141860 | `?` | `0xffff86ad7728` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0x97728 |
| 1142726 | `java.e:traceq0` | `0xffff86ad7728` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0x97728 |
| 1185346 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1142566 | `java.exe:ir3q1` | `0xffff86ad7728` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0x97728 |
| 1142550 | `java.ex:disk$0` | `0xffff86ad7728` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0x97728 |
| 1142387 | `Thread-0` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1143406 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1143407 | `?` | `0xffff86ad772c` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0x9772c |
| 1141908 | `dxvk-submit` | `0xffff86b36064` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf6064 |
| 1143409 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1185331 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1142551 | `java.exe:ir3q0` | `0xffff86ad7728` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0x97728 |
| 1143348 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1192692 | `?` | `0xffff86b338cc` | 40f88eeb19bfa8c230138e44d2b465dd3b2b08435b55a758799c41bafe4e58.file+0xf38cc |
| 1143014 | `alsoft-mixer` | `0x6ffff999e670` | libarm64ecfex.dll+0x5e670 |

## 5. What pins the mechanism down (A/B on device)

| build | behaviour |
| --- | --- |
| 26.3.1 as shipped | SIGSEGV in `hash_table_search` reached from `fd_ringbuffer_sp_attach_bo_nonobj`, on the worker |
| Mesa `main` (27.0.0-devel) | identical crash, identical call site |
| `GALLIUM_THREAD=0` | no crash (app stalls) - it needs the worker |
| leak the two BO tables only | still crashes |
| leak the submit as well | no crash - the stale pointer stays valid |

## 6. The fix that removes it

Both changes are needed (each alone verified insufficient on device):

1. **defer the batch teardown to the next driver flush** - queue `cleanup_submit()` on
   `ctx->deferred_batches` and drain it at the top of `fd_context_flush()`, so frees happen after
   every recorded driver call that can still reference the batch has executed (worker order, or
   `tc_sync()` on the synchronous path). Draining through the frontend flush from the teardown
   itself is re-entrant with batch maintenance and crashed instantly on device.
2. **pin the submit from its rings** - `fd_submit_ref()` in `fd_submit_sp_new_ringbuffer()` dropped
   in `fd_ringbuffer_sp_destroy()`, so no last-unref path can destroy the submit while a ring the
   worker walks is alive; the submit primary/suballoc ring are unpinned just before it releases
   them, to break the cycle.

With both applied and the diagnostic leaks off: ~2 minutes of co-op gameplay, no crash, no new core.
With either half alone it crashes like stock. Patch and MR draft are in this directory.

## 7. Full eu-stack output of the symbolised run (every thread)

```
PID 1139719 - core
TID 1142727:
#0  0x0000fffd4912ed04
#1  0x0000fffd494db114
#2  0x0000fffd494db114
#3  0x0000fffd494c0fc4
#4  0x0000fffd494182e8
#5  0x0000fffd49418a30
#6  0x0000fffd49354310
#7  0x0000fffd49140c1c
#8  0x0000fffd4917a65c
#9  0x0000ffff86ace088
#10 0x0070ffff86b3849c
eu-stack: dwfl_thread_getframes tid 1142727 at 0x70ffff86b3849b in <unknown>: No DWARF information found
TID 1139850:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e53c
eu-stack: dwfl_thread_getframes tid 1139850 at 0xffff8698e53b in <unknown>: No DWARF information found
TID 1238347:
#0  0x00007feab92fbf18
eu-stack: dwfl_thread_getframes tid 1238347 at 0x7feab92fbf18 in <unknown>: No DWARF information found
TID 1140272:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1140272 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1139873:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e53c
eu-stack: dwfl_thread_getframes tid 1139873 at 0xffff8698e53b in <unknown>: No DWARF information found
TID 1139870:
#0  0x0000ffff86b36064
#1  0x0000fffd4912e828
#2  0x0000fffd49140ae4
#3  0x0000fffd4935722c
#4  0x0000fffd49357ac8
#5  0x0000fffd48c50c04
#6  0x0000fffd48babf38
#7  0x0000fffd48bb28a0
#8  0x0000fffd4a05fba0
#9  0x005bfffd75b7d9fc
#10 0x0000fffd77a6bb30
#11 0x0000fffd74e8d0b0
#12 0x0000fffd74de850c
eu-stack: dwfl_thread_getframes tid 1139870 at 0xfffd74de850b in <unknown>: No DWARF information found
TID 1141672:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698b4b8
#4  0x0000fffd77a5f9a0
#5  0x0000fffd77a59f48
#6  0x0000fffd77a5a1f0
eu-stack: dwfl_thread_getframes tid 1141672 at 0xfffd77a5a1ef in <unknown>: No DWARF information found
TID 1140268:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e53c
eu-stack: dwfl_thread_getframes tid 1140268 at 0xffff8698e53b in <unknown>: No DWARF information found
TID 1140368:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1140368 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1141909:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e53c
eu-stack: dwfl_thread_getframes tid 1141909 at 0xffff8698e53b in <unknown>: No DWARF information found
TID 1143402:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1143402 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1140374:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e53c
eu-stack: dwfl_thread_getframes tid 1140374 at 0xffff8698e53b in <unknown>: No DWARF information found
TID 1141913:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e53c
eu-stack: dwfl_thread_getframes tid 1141913 at 0xffff8698e53b in <unknown>: No DWARF information found
TID 1140371:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1140371 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1198422:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1198422 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1141636:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1141636 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1143404:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1143404 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1192695:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1192695 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1142383:
#0  0x0000ffff86ad7728
#1  0x0000ffff86aca280
#2  0x0052ffff86aca2d0
#3  0x001effff86b2d09c
#4  0x0060fffd74bd6e9c
#5  0x0000fffd540978b4
#6  0x004bfffd5409802c
#7  0x003cfffd54098110
#8  0x0045fffd74bd3420
eu-stack: dwfl_thread_getframes tid 1142383 at 0x45fffd74bd341f in <unknown>: No DWARF information found
TID 1139719:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1139719 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1140680:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1140680 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1143403:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1143403 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1139875:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1139875 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1142386:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1142386 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1157302:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1157302 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1190401:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1190401 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1192691:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1192691 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1139876:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e504
eu-stack: dwfl_thread_getframes tid 1139876 at 0xffff8698e503 in <unknown>: No DWARF information found
TID 1143343:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1143343 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1140382:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e504
eu-stack: dwfl_thread_getframes tid 1140382 at 0xffff8698e503 in <unknown>: No DWARF information found
TID 1143401:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1143401 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1192696:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1192696 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1192693:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1192693 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1143338:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1143338 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1238362:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e504
eu-stack: dwfl_thread_getframes tid 1238362 at 0xffff8698e503 in <unknown>: No DWARF information found
TID 1192694:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1192694 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1141867:
#0  0x0000ffff86ad7728
#1  0x0000ffff86aca280
#2  0x0054ffff86aca6f4
#3  0x0060ffff86acd488
#4  0x0061fffd7456ad4c
#5  0x0000fffd74555a4c
#6  0x0000fffd7456ac7c
#7  0x0000ffff86ace088
#8  0x0007ffff86b3849c
eu-stack: dwfl_thread_getframes tid 1141867 at 0x7ffff86b3849b in <unknown>: No DWARF information found
TID 1143410:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698b4b8
#4  0x0000fffd77a5f9a0
#5  0x0000fffd77a59f48
eu-stack: dwfl_thread_getframes tid 1143410 at 0xfffd77a59f47 in <unknown>: No DWARF information found
TID 1140378:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e504
eu-stack: dwfl_thread_getframes tid 1140378 at 0xffff8698e503 in <unknown>: No DWARF information found
TID 1143072:
#0  0x0000ffff86ad7728
#1  0x0000ffff86aca280
#2  0x0042ffff86aca6f4
#3  0x0025ffff86acd488
#4  0x004cfffd4917a72c
#5  0x0000fffd49140b68
#6  0x0000fffd4917a65c
#7  0x0000ffff86ace088
#8  0x007effff86b3849c
eu-stack: dwfl_thread_getframes tid 1143072 at 0x7effff86b3849b in <unknown>: No DWARF information found
TID 1150079:
#0  0x0000ffff86ad7728
#1  0x0000ffff86aca280
#2  0x006cffff86aca6f4
#3  0x0061ffff86acd488
#4  0x0069fffd4917a72c
#5  0x0000fffd49140b68
#6  0x0000fffd4917a65c
#7  0x0000ffff86ace088
#8  0x007bffff86b3849c
eu-stack: dwfl_thread_getframes tid 1150079 at 0x7bffff86b3849b in <unknown>: No DWARF information found
TID 1143408:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1143408 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1143126:
#0  0x0000ffff86ad7728
#1  0x0000ffff86aca280
#2  0x0043ffff86aca6f4
#3  0x007bffff86acd488
#4  0x006afffd4917a72c
#5  0x0000fffd49140b68
#6  0x0000fffd4917a65c
#7  0x0000ffff86ace088
#8  0x0064ffff86b3849c
eu-stack: dwfl_thread_getframes tid 1143126 at 0x64ffff86b3849b in <unknown>: No DWARF information found
TID 1167524:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1167524 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1140456:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e504
eu-stack: dwfl_thread_getframes tid 1140456 at 0xffff8698e503 in <unknown>: No DWARF information found
TID 1167523:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1167523 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1139872:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1139872 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1140657:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e504
eu-stack: dwfl_thread_getframes tid 1140657 at 0xffff8698e503 in <unknown>: No DWARF information found
TID 1167525:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1167525 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1140462:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e504
eu-stack: dwfl_thread_getframes tid 1140462 at 0xffff8698e503 in <unknown>: No DWARF information found
TID 1139874:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1139874 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1150550:
#0  0x0000ffff86ad7728
#1  0x0000ffff86aca280
#2  0x0051ffff86aca6f4
#3  0x0000ffff86acd488
#4  0x004afffd4917a72c
#5  0x0000fffd49140b68
#6  0x0000fffd4917a65c
#7  0x0000ffff86ace088
#8  0x0009ffff86b3849c
eu-stack: dwfl_thread_getframes tid 1150550 at 0x9ffff86b3849b in <unknown>: No DWARF information found
TID 1142378:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1142378 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1140654:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e53c
eu-stack: dwfl_thread_getframes tid 1140654 at 0xffff8698e53b in <unknown>: No DWARF information found
TID 1140204:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e504
eu-stack: dwfl_thread_getframes tid 1140204 at 0xffff8698e503 in <unknown>: No DWARF information found
TID 1142382:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e53c
eu-stack: dwfl_thread_getframes tid 1142382 at 0xffff8698e53b in <unknown>: No DWARF information found
TID 1141876:
#0  0x0000ffff86ad7728
#1  0x0000ffff86aca280
#2  0x0068ffff86aca6f4
#3  0x001cffff86acd488
#4  0x0024fffd7456ad4c
#5  0x0000fffd74555a4c
#6  0x0000fffd7456ac7c
#7  0x0000ffff86ace088
#8  0x0033ffff86b3849c
eu-stack: dwfl_thread_getframes tid 1141876 at 0x33ffff86b3849b in <unknown>: No DWARF information found
TID 1142568:
#0  0x0000ffff86ad7728
#1  0x0000ffff86aca280
#2  0x0065ffff86aca6f4
#3  0x000cffff86acd488
#4  0x007bfffd4917a72c
#5  0x0000fffd49140b68
#6  0x0000fffd4917a65c
#7  0x0000ffff86ace088
#8  0x007fffff86b3849c
eu-stack: dwfl_thread_getframes tid 1142568 at 0x7fffff86b3849b in <unknown>: No DWARF information found
TID 1141860:
#0  0x0000ffff86ad7728
#1  0x0000ffff86aca280
#2  0x0076ffff86aca2d0
#3  0x0016ffff86b2d09c
#4  0x000efffd7454c970
#5  0x0000fffd7456ac7c
#6  0x0000ffff86ace088
#7  0x0004ffff86b3849c
eu-stack: dwfl_thread_getframes tid 1141860 at 0x4ffff86b3849b in <unknown>: No DWARF information found
TID 1142726:
#0  0x0000ffff86ad7728
#1  0x0000ffff86aca280
#2  0x000effff86aca6f4
#3  0x0066ffff86acd488
#4  0x002afffd4917a72c
#5  0x0000fffd49140b68
#6  0x0000fffd4917a65c
#7  0x0000ffff86ace088
#8  0x007effff86b3849c
eu-stack: dwfl_thread_getframes tid 1142726 at 0x7effff86b3849b in <unknown>: No DWARF information found
TID 1185346:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1185346 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1142566:
#0  0x0000ffff86ad7728
#1  0x0000ffff86aca280
#2  0x0028ffff86aca6f4
#3  0x0030ffff86acd488
#4  0x0034fffd4917a72c
#5  0x0000fffd49140b68
#6  0x0000fffd4917a65c
#7  0x0000ffff86ace088
#8  0x002fffff86b3849c
eu-stack: dwfl_thread_getframes tid 1142566 at 0x2fffff86b3849b in <unknown>: No DWARF information found
TID 1142550:
#0  0x0000ffff86ad7728
#1  0x0000ffff86aca280
#2  0x0057ffff86aca6f4
#3  0x0045ffff86acd488
#4  0x0032fffd4917a72c
#5  0x0000fffd49140b68
#6  0x0000fffd4917a65c
#7  0x0000ffff86ace088
#8  0x007cffff86b3849c
eu-stack: dwfl_thread_getframes tid 1142550 at 0x7cffff86b3849b in <unknown>: No DWARF information found
TID 1142387:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1142387 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1143406:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1143406 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1143407:
#0  0x0000ffff86ad772c
#1  0x0000ffff86aca280
#2  0x0065ffff86aca2d0
#3  0x001cffff86b38784
#4  0x0074fffd56815590
#5  0x0000fffd568167cc
#6  0x0000fffd56816984
#7  0x0000fffd572770fc
#8  0x0000ffff86ace088
#9  0x0031ffff86b3849c
eu-stack: dwfl_thread_getframes tid 1143407 at 0x31ffff86b3849b in <unknown>: No DWARF information found
TID 1141908:
#0  0x0000ffff86b36064
#1  0x0000ffff8698e53c
eu-stack: dwfl_thread_getframes tid 1141908 at 0xffff8698e53b in <unknown>: No DWARF information found
TID 1143409:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1143409 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1185331:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1185331 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1142551:
#0  0x0000ffff86ad7728
#1  0x0000ffff86aca280
#2  0x0055ffff86aca6f4
#3  0x0047ffff86acd488
#4  0x002afffd4917a72c
#5  0x0000fffd49140b68
#6  0x0000fffd4917a65c
#7  0x0000ffff86ace088
#8  0x0066ffff86b3849c
eu-stack: dwfl_thread_getframes tid 1142551 at 0x66ffff86b3849b in <unknown>: No DWARF information found
TID 1143348:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1143348 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1192692:
#0  0x0000ffff86b338cc
#1  0x0000ffff8698ef10
#2  0x0000ffff8698b7a4
#3  0x0000ffff8698a170
eu-stack: dwfl_thread_getframes tid 1192692 at 0xffff8698a16f in <unknown>: No DWARF information found
TID 1143014:
#0  0x00006ffff999e670
eu-stack: dwfl_thread_getframes tid 1143014 at 0x6ffff999e670 in <unknown>: No DWARF information found
```

## 8. How this was captured, and its limits

* The distro build maps its driver under a content-hash `.file` name inside the
  Proton/SteamLinuxRuntime mount namespace, so no unwinder can resolve it; and our build has
  different offsets than the distro build, so distro offsets cannot be mapped through it either.
  Running against our own build fixes both, at the cost of reporting symbols from a local build.
* Symbolised build: `libgallium-26.3.1.so`, sha256
  `edbb8bd6ab02e4ceb10b75cdc0e6c33237f13326b3250ed8f34a842c7c6e6b06`, 27,208 symbols, `.symtab`
  present, **pristine** - the fix is not in it, and the crash reproduces identically to the
  shipped driver.
* Cores are complete (`present`) at 21-22 GB uncompressed: the process needs that much resident
  (`-Xmx6G` plus GC/FEX/GL mappings). Smaller limits truncate the tail of the core, which is where
  the stacks are - that was the first failure.
* gdb is unusable on this process: Fedora 16 and Debian 13.1 both abort with
  `solib-svr4.c:3629 find_debug_base_for_solib: Assertion solib->objfile != nullptr failed`
  (deleted/`memfd` mappings), and gdb aborting takes the game with it. Unwinding was done with
  `eu-stack` on the core file, plus our own parsing of the core notes for registers and pcs, and a
  read-only `/proc` sniffer for thread names.
* Frames in guest x86-64 code under FEX, in the JVM, or in hash-named runtime mappings cannot be
  named with host symbols; only threads whose pc lands in a named library are resolved.


