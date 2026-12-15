# Reproducer: freedreno threaded-context submit/ring use-after-free

Companion to [`../mesa-freedreno-submit-bo-table-uaf.md`](../mesa-freedreno-submit-bo-table-uaf.md).
The verified reproduction is the game (Eden Crafters, Steam app `2570210`, on an
Adreno 830 device running OpenGL through the threaded context); this harness
targets the *same* race so a reviewer can A/B a Mesa build without the game.

**Status: not yet verified to trigger the fault on device.** The stress pattern
matches the crash trace (batch eviction on one thread + reloc emission on the tc
worker), but a reproducer that fires on demand has not been isolated yet - treat
this as a best-effort harness, and the game trace as the evidence.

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
./build.sh            # needs libegl1-mesa-dev + libgles2-mesa-dev
./run.sh              # 120 s, threads=1, 24 render targets
./run.sh --seconds 300 --threads 4 --fbos 32
```

Run it on the device with the Mesa build under test:

```sh
# system Mesa
./run.sh --seconds 300
# or a patched libgallium, e.g. the one built for the ARM64 handset:
LD_LIBRARY_PATH=$HOME/mesa-fix ./run.sh --seconds 300
```

Expected: with the bug, a crash (exit 139) in `hash_table_search()` on `gdrv0`;
with [`0001-freedreno-...patch`](0001-freedreno-fix-submit-ring-use-after-free-raced-by-the-threaded-context.patch)
applied, it runs to completion (`[repro] survived: ...`).

## Bracketing the mechanism (why each ingredient matters)

| setting | expectation |
| --- | --- |
| `MESA_GLTHREAD=true GALLIUM_THREAD=1` | the racing configuration (default of `run.sh`) |
| `GALLIUM_THREAD=0` | no tc worker: the crash disappears (diagnostic only) |
| `MESA_GLTHREAD=false` | no threaded context at all: no crash |
| `MESA_SHADER_CACHE_DISABLE=true` | unrelated (ruled out during diagnosis) |

## Files

| file | purpose |
| --- | --- |
| `repro.c` | the stress test (EGL/GLES2, render-target churn + no `glFinish`) |
| `build.sh` | builds `./repro` |
| `run.sh` | runs it with the threaded context enabled |
| `0001-*.patch` | the fix, as a GitLab-ready commit (`git am`-able) |
| `MR-description.md` | draft merge-request text |

The bundled `0001-*.patch` has its author identity redacted (repo rule: no
personal data in commits). Run `./make-patch.sh` to regenerate it with your own
git identity before `git am`, or just push the branch from `artifacts/mesa`.
