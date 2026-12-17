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

Headless on a handset (the recipe used for the status table above).
`EGL_PLATFORM=surfaceless` needs no display; the driver is printed at startup, so a
silent software fallback cannot be mistaken for a pass:

```sh
EGL_PLATFORM=surfaceless MESA_GLTHREAD=true GALLIUM_THREAD=1 ./repro \
    --seconds 60 --fbos 32 --threads 2
```

Expected: with the bug, a crash (exit 139) in `hash_table_search()` on `gdrv0`;
with [`0001-freedreno-...raced-by-th.patch`](0001-freedreno-fix-submit-ring-use-after-free-raced-by-th.patch)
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
| `fix-rationale.md` | why the fix is shaped this way, and every alternative that was tried |
| `rob-response.md` | answers to the reviewer's questions (contexts, threads, merging, a trace) |
| `symbolised-stacks-20261216.md` | all-thread dump at the SIGSEGV, symbolised |
| `make-patch.sh` | regenerate `0001-*.patch` with your own git identity |

The bundled `0001-*.patch` has its author identity redacted (repo rule: no
personal data in commits). Run `./make-patch.sh` to regenerate it with your own
git identity before `git am`, or just push the branch from `artifacts/mesa`.
