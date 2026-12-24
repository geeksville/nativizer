---
name: mac-on-arm-linux
description: Build, deploy, patch and debug macOS arm64 games running under Machlator (Darwin/ObjC/AppKit + Metal->Vulkan) on ARM64 Linux handhelds (AYN Odin 3 / Armada OS). Use when bringing up a macOS game under Machlator, triaging a black screen, hang, stall or SIGSEGV, symbolizing Mach-O or Machlator frames, inspecting AIR/SPIR-V/IR3 shaders or Metal draw state, or authoring upstream-ready patches on top of the Machlator submodule.
---

# Bringing up and debugging macOS arm64 games on ARM64 Linux (Machlator)

Machlator executes the game's **native arm64 Mach-O** directly on ARM64 Linux — no CPU emulation. It supplies the Darwin ABI, ObjC runtime, Foundation/AppKit shims, and translates Metal (AIR bitcode) to Vulkan (SPIR-V -> Turnip/Adreno).

Worked examples in this repo: `mac-experiment/` (No Man's Sky 4.70, Len's Island, Valheim, Stray and Factorio 2.1.28 on Odin 3 / Armada OS), with `PLAN.md`, `tools/`, the shared series under `patches/common/{fixes,optimize}/` and `patches/jvm/fixes/`, and evidence in `recon/01..06`. The source of truth for the live patch list is `mac-experiment/patches/common/README.md` + `patches/jvm/README.md` (the early NMS, Len's Island, Valheim and presentation patches are merged upstream and their files deleted); the Factorio bring-up (`fixes/0001`-`0006`) is upstream PR [K1rAQu/Machlator#155](https://github.com/K1rAQu/Machlator/pull/155), branch `geeksville/Machlator:pr-factorio`.

Not this skill: `target-container-build` (rebuilding Mesa/Wine/Proton on-device), `debug-stacked-runtimes` (FEX/Wine/JVM/Mesa), `reverse-engineering` (reimplementing vendor JNI libs), `benchmarking` (A/B performance claims).

## 1. Architecture & repo conventions (`mac-experiment/`)

- **Submodule stays pristine:** `mac-experiment/machlator` is never edited directly. All changes live as numbered `git format-patch` files in `mac-experiment/patches/<game>/NNNN-<area>-<what>.patch`.
- **Remotes:** the submodule's **`origin` is our fork (`github.com/geeksville/Machlator`)** and **`upstream` is `github.com/K1rAQu/Machlator`** (set in the superproject's `.gitmodules`, so a fresh clone gets the same). Push work-in-progress branches to `origin`; patches go *upstream* as PRs against `K1rAQu/Machlator`. `tools/build-machlator.sh` reads the submodule with `git archive`, so it never touches either remote.
- **ALWAYS refresh the base from upstream before any test / build / patch work:** the superproject's 'base' for changes must stay reasonably current wrt upstream. Before building a dev runtime (`tools/build-machlator.sh --install`), running a Machlator perf capture, or authoring/re-exporting a patch series:
  ```bash
  git -C mac-experiment/machlator fetch upstream
  git -C mac-experiment/machlator checkout upstream-main
  git -C mac-experiment/machlator merge --ff-only upstream/main   # or checkout --detach <upstream commit>
  ```
  Then rebuild/reinstall `machlator-dev` so the device uses the fresh base, and commit the updated submodule gitlink in the superproject. Re-pinning an explicit commit is `git -C mac-experiment/machlator checkout <commit>` (then commit the new gitlink). As of 2026-12-24 the dev base is `8db20c3` (0.5.93): `patches/common/fixes/0001`–`0006` (GPU allocation guard, `NSData initWithBytesNoCopy:`, PNG/JPEG decode, MSL template/matrix fixes, `NSBitmapImageRep` pool release, missing Darwin math/Unwind symbols; PR #155), `patches/common/optimize/0001`–`0003` (`kShaderCacheVersion` `73 -> 74`), `patches/jvm/fixes/0001` — read `mac-experiment/patches/common/README.md` and `patches/jvm/README.md` for the live list.
- **Patch hygiene on every refresh:** upstream merges our series often. After `git fetch upstream`, read `git log --oneline <old-base>..upstream/main` and the `patches/*/README.md` files; delete `.patch` files whose changes are already upstream (do not carry duplicates), rebase the rest in a scratch worktree, re-export with `git format-patch` to the same filenames, and verify the whole series applies cleanly (`git am -3` on a fresh worktree at the new base) before `tools/build-machlator.sh`. Because `build-machlator.sh` `git am`s `patches/<name>/{fixes,optimize,debug}` in order over `patches/*/`, keep the `kShaderCacheVersion` bump in the one patch that owns it and resolve any conflict there deliberately.
- **Two compat tools side by side on the device:** never overwrite Armada's packaged `~/.local/share/Steam/compatibilitytools.d/machlator/`. Install dev builds as `machlator-dev` ("Machlator DEV (macOS arm64)") so A/B comparison in Steam Properties > Compatibility is one click.
- **Unstripped dev binary:** `tools/build-machlator.sh` builds `linux/out/machlator` **without** `--package` (keeps `.symtab`, ~35 MB) so `machlator+0x…` crash/stall frames symbolize cleanly.
- **Patch author identity:** upstream patches carry `Kevin Hester <kevinh@geeksville.com>` (git metadata is exempt from PII rules per `.clinerules/privacy-rules.md`). Each patch header must cite the exact log line it answers.
- **Document every fix:** keep one boot-log table (`recon/03-boot-log.md`), one deep-dive record per major defect (`recon/04-…`), and a row per patch in `patches/<game>/README.md`.

## 2. Build & deploy workflow (fast loop vs. clean build)

Machlator cross-compiles for Linux aarch64 on the workstation inside upstream's `machlator-linux-cross:3` container (`linux/docker`, LLVM + libc++).

### Clean full build & install (for final validation / after exporting a patch)
```bash
cd mac-experiment
tools/build-machlator.sh --install
```
Gotchas:
- **`build-machlator.sh` wipes and recreates `artifacts/build/src` from `git archive` + `git am`**. Always commit and export your patch *before* running `build-machlator.sh`, or your edits are gone.
- **Docker buildx needs `--load`** when building the cross image the first time, otherwise the image stays in the buildx cache and `docker run` cannot find it.
- **Long builds outlive a 30 s tool call:** launch detached (`setsid nohup … > /tmp/build.log 2>&1 < /dev/null &`) and poll `tail /tmp/build.log`.

### Fast incremental build (5–35 s) during active debugging
Edit directly in `artifacts/build/src/runtime/...`, compile only changed units, and rsync the binary:
```bash
SRC=mac-experiment/artifacts/build/src
setsid nohup docker run --rm -v "$SRC:/src" -w /src machlator-linux-cross:3 \
  python3 linux/build_linux.py -j "$(nproc)" > /tmp/inc.log 2>&1 < /dev/null &
# once built:
rsync -a "$SRC/linux/out/machlator" \
  odin3:.local/share/Steam/compatibilitytools.d/machlator-dev/machlator
```
Note: `metal_runtime.cpp` is a unity build (`#include "metal_runtime_*.inl"`), so editing any `.inl` recompiles only 1 TU + link (~30 s). Discard temporary diagnostic edits (`git checkout -- …`) before cutting the clean numbered patch and running a full `build-machlator.sh --install`.

### If the devcontainer has no docker/podman socket
`tools/build-machlator.sh` and the incremental loop above assume upstream's `machlator-linux-cross:3` image. When the devcontainer cannot reach a container runtime (e.g. a podman sandbox with no socket, 2026-12-24), replicate `linux/docker/Dockerfile` inside the devcontainer instead:

- arm64 cross packages: `lld-18`, `ninja-build`, `libc6-dev:arm64`, `libgcc-13-dev:arm64`, `linux-libc-dev:arm64`, and the arm64 client libs (`libx11*`, `libxcb*`, `libpulse`, `libvulkan`, `libxcb-xinput`).
- LLVM 18.1.8 runtimes (`libc++`, `libc++abi`, `libunwind`) with `LIBCXX_ABI_NAMESPACE=__ndk1`, installed into `/opt/ndkcxx`.
- FFmpeg 8.0.1 headers: configure and copy `*.h` into `/opt/ffmpeg8/include` (headers only; the unstripped binary links no FFmpeg libs).
- From the patched tree: `python3 linux/build_linux.py -j $(nproc) --version <ver>` -> 143/143 targets, ~45 MB unstripped (`artifacts/build/machlator-<base>-patched`). Copy it to odin3 `.../compatibilitytools.d/machlator-dev/machlator` and record the sha256.

### Running off-Steam vs. Game Mode
- **Off-Steam fast loop:** `MACHLATOR_BIN=dev tools/nms.sh run 40` (pushes `run-nms.sh` + `symbolize.py`, runs under `timeout -s TERM`, pulls logs to `artifacts/runs/<stamp>/`, and symbolizes).
- **Exonerate platform layers early:** run off-Steam with `VELA=off` (`DISABLE_VELA_NPU=1 DISABLE_VELA_NPUSR=1`) to rule out Steam's launch chain and device NPU/GPU-spoof layers before touching Machlator.
- **Pull a Steam Game Mode run:** `tools/nms.sh collect` pulls `~/.local/share/Steam/.../compatdata/<appid>/machlator/logs/`.
- **Process cleanup trap:** never run `pkill -f` with a pattern that matches your own ssh/shell command line (it sends `SIGTERM` to your own command). Check PIDs with `ps -eo pid,cmd | grep ... | grep -v grep` and kill explicit PIDs. `pgrep -f '<pattern>'` has the same self-match: the remote `bash -c 'pgrep -f …'` carries the pattern, so it always matches. `pgrep -x machlator` never matches either: the game renames its main thread, so its `comm` is **`MainThread`** — list instances with `ps -eo pid,args | grep "machlator-dev/machlator --data"` (each visible as `timeout -s TERM …` plus its child).
- **A run started over ssh dies with the session:** Armada's logind kills the session scope, so `nohup`/`setsid` (and even a detached local wrapper) do not survive the ssh going away — the game vanishes mid-session with no shutdown lines in the log. For a session the player keeps, start it under the user manager: `ssh odin3 'systemd-run --user --unit=nms-play --collect --setenv=SECS=1800 … /bin/bash -lc "bash ~/nms-probe/run-nms.sh"'` (`systemctl --user stop nms-play` to end it). Check there is only **one** `machlator` before starting another; two against the same `--data` dir fight over the display and the caches.
- **Shared data dir:** `<data>/shader_cache/vNN` and `pso_library/` persist across runs; never wipe them unnecessarily, and never run two `machlator` instances against the same `--data` dir at the same time.

## 3. Triage playbook — staged bring-up

Work strictly one blocker at a time in this order:

### Stage A — Crashes, guest signal handlers & deadlocks
- **Symptom:** black screen with 0 frames, `Caught SIGSEGV`, and process hangs instead of exiting.
- **Why:** games install their own `signal(SIGSEGV, HandleSignal)` which can deadlock (e.g. `pthread_mutex_lock` in crash reporter), hiding the real PC and making the hang look like a freeze.
- **Tool:** `MACHLATOR_TRACE_SIGNALS=1` (`patches/nms/debug/0001`+`0002`+`0003`) writes Machlator's full fault report (registers, PC/LR, guest + host stack, memory around registers) *before* entering the guest handler, and kills hung fatal handlers (SEGV/BUS/ABRT only — **never** watchdog SIGILL/SIGTRAP because HttpClient/PlayFab/JVM run `SIGILL` CPU-feature probes and leave via `siglongjmp`) after 2 s (`_exit(128+sig)`). The watchdog is armed only under that trace, and one watch slot per thread.
- **Symbolizing:** many macOS binaries (and bundled `.framework`s!) keep huge `LC_SYMTAB` tables (NMS: 1.17 M symbols; `PlayFabPartyMac`: 301 k symbols). Use `tools/symbolize.py` on the device (the 31 GB binary stays there; `__TEXT` starts at offset 0 of the arm64 fat slice, so `guest_vm = 0x100000000 + offset`) and pipe `__Z` → `_Z` through `c++filt` on the workstation.
- **Disassembling guest code:** read the arm64 slice of the Mach-O fat binary (`cputype == 0x0100000c`), grab the exact bytes over ssh, and disassemble locally with `capstone` (in `/tmp/venv/bin/python`). Decode `bl` targets directly against the Mach-O symtab (`_objc_msgSend$<selector>` stubs make ObjC call sequences trivial to read without a debugger).

### Stage B — Stalls before first frame (0 presents)
- **Check per-thread CPU first:** one thread at 1.00 core with all others at 0.00 = an infinite spin, not a wait/deadlock.
- **Symbolize the frame-stall sample** (`Frame stall: no present …`), then disassemble the loop in the guest binary.
- **Classic Machlator trap:** capability-enumeration loops that walk upward until a query returns `NO` (e.g. `while ([device supportsFeatureSet:++i])` spun forever because Machlator returned `YES` for every ID). Answer like a real Mac.

### Stage C — Framework / ObjC / Darwin gaps
- **Window lifetime:** AppKit keeps a visible window alive (`makeKeyAndOrderFront:`/`orderFront:` retains, `close`/`orderOut:` releases). Engines like The Forge release the `NSWindow` right after showing it — without that retain, glibc reuses the freed memory and the next ObjC message crashes in `mlr_objc_lookup_imp` reading garbage (e.g. `1.0f` = `0x3f800000`) as `isa`.
- **Foreign / clobbered `isa`:** guard every class-chain walk against non-runtime class pointers (`is_host_class()`), log once, and return "not implemented" instead of segfaulting.
- **Linked vs. `dlopen`ed frameworks:** `set_dlsym_override` (e.g. `install_offline_playfab_party`) **only intercepts `dlopen`/`dlsym`**. If a game *links* a framework (`Mapped ... Registered N trie exports`), `dlsym` is never consulted — either fix the real missing Darwin/Foundation API the framework needs (preferred: e.g. `+[NSDictionary dictionaryWithContentsOfFile:]` + synthetic `/System/Library/CoreServices/SystemVersion.plist` fixed linked `PlayFabPartyMac` cleanly) or replace the whole image via `resolver.register_host_library_symbol` + `dyld.add_host_provided_dylib`.
- **Check `Unimplemented ObjC selector` and `UNRESOLVED` lines:** a single nil return (especially feeding `UTF8String` into `std::string(nullptr)`) is often the whole crash. **Missing math/libc/Foundation symbols sometimes show up as wrong values, not crashes:** with `___fpclassifyd` unbound, `0.0` formatted as `0e-2147483648` and Factorio looked for a `parameter-0e-2147483648.png`; `___fpclassify{d,f,l}` (map to Darwin `FP_*` 1..5), `___isfinite{f,l}`, `___is{nan,inf,normal}{d,f}`, `_mblen` and missing `__Unwind_*` personality/backtrace symbols were added in `fixes/0006`.
- **Image decode and buffer ownership:** `NSBitmapImageRep -bitmapData` needs real PNG (`libpng16.so.16`) and JPEG (`libjpeg.so.62`/`.8`, ABI 62 & 80) decoders (`fixes/0003`); `+[NSBitmapImageRep imageRepWithData:]` must be pool-managed so decoded RGBA buffers are released when the caller drains its `NSAutoreleasePool` (`fixes/0005`; otherwise the sprite loader leaked ~18 GiB).
- **MSL front-end gaps are compile-time and the offline bench finds them without the game:** run `tests/test_msl/msl_bench_main.cpp` (host clang++) over the depot's `.metal` files (3 variants each). Fixed in `fixes/0004`: `size_t`/`ptrdiff_t`/`long`/`ulong`/`int64_t`/`uint64_t` non-type template parameters (`spvUnsafeArray<T, Num>`) and helper functions returning matrix types (`float3x3`); `fast::`/`precise::` qualifiers need upstream `972dc40` (0.5.93). Factorio MSL went 309 ok / 11 fail to 330/330.

### Stage D — Black screen while rendering (`Present frame #N` advances, audio/input work)
Never guess — bisect systematically with measurements:

1. **Measure the presented image (`MACHLATOR_PERF_DIAG=1`, `0010`):**
   - Enables Machlator's built-in **Flash probe** (copies an 8x8 grid of every presented swapchain image back on GPU and logs `brightness min/avg/max` and `presented without being rendered` every 10 s).
   - **Run a control game** (e.g. Unity macOS title like Thronefall) under the exact same `machlator-dev` binary. Control `brightness > 0` + target `min 0 avg 0 max 0` proves window/swapchain/compositor are fine and the black is the target's own frame.
2. **Use Machlator's built-in on-demand GPU probes** (poll thread runs **only** when `MACHLATOR_PERF_DIAG=1`; files live in the run's `<log dir>` and are deleted once consumed):
   - `machlator_probe` (first line = label): dumps 16x16 texel grids of every render pass attachment before/after (`PROBE` / `PROBEBIND` lines).
   - `machlator_rtdump`: captures whole render targets of one frame.
   - `machlator_texdump` (`<shader_tag> max=6`, e.g. `fs:0865f1d3cd65 max=6`): reads back textures a shader stage samples.
   - `machlator_skip_passes` (`fs:0865f1d3cd65`): drops matching draws live to identify which shader owns the frame.
3. **Check shader translation fallbacks (`AIR->SPIR-V fallback`):**
   - A fallback shader draws nothing. Fix the missing AIR op / lowering rule **and always bump `kShaderCacheVersion` in `metal_shaders.hpp`** — translation failures are cached on disk too, so without a version bump existing caches keep returning the broken fallback forever.
4. **Separate "nothing reaches the image" from "draws paint black":**
   - `MACHLATOR_SWAP_CLEAR=magenta` (clear the swapchain pass magenta) + `MACHLATOR_NO_BLEND=1` (disable blending) + `MACHLATOR_NO_DEPTH=1` (disable depth test):
     - Still pure magenta → **draws write zero pixels** (culled, NaN/Inf clip coords, bad vertex layout, missing uniforms, or zero `colorWriteMask`).
     - Turns black → fragments *are* running and writing black (check sampled textures / bindless slots / lighting uniforms).
   - `MACHLATOR_BINDLESS_FALLBACK=magenta`: clears the 1x1 bindless fallback images magenta to see if shaders are reading unregistered bindless slots.
5. **Read the IR3 assembly + dump live draw buffers (`read_indirect_draw_args`):**
   - With `MACHLATOR_PERF_DIAG=1`, Machlator dumps Turnip **IR3 disassembly** for hot pipelines straight into `run.log`.
   - Push-constant register mapping in IR3 (`PushConstantsData` in `metal_runtime_core_state.inl`):
     - `c0.xy` = `vs_args_bda`, `c0.zw` = `fs_args_bda`
     - `c1.xy` = `cs_args_bda`, `c1.zw` = `null_bda`
     - `c2.xy` = `tbuf_table_bda`, `c2.zw` = `bufs_a[0]` (VS `[[buffer(0)]]`)
     - `c3.xy` = `bufs_a[1]` (VS `[[buffer(1)]]`), `c3.zw` = `bufs_a[2]` … up to `bufs_a[7]` (`c6.xy`)
     - `c6.zw` = `bufs_b[0]` (FS `[[buffer(0)]]`), `c7.xy` = `bufs_b[1]`, `c7.zw` = `bufs_b[2]`, `c8.xy` = `bufs_b[3]` …
   - Dump `enc->vs_args.buffers[0..31]`, `enc->fs_args.buffers[0..31]`, `active_pso->vertex_input`, `active_pso->blend[0]`, and the first 16 words of each bound buffer via `read_indirect_draw_args()` (which lazily maps Private buffers). Compare the slots the IR3 preamble reads against what is actually bound and non-zero.
6. **Check Metal reflection APIs when `MTLArgumentEncoder` shows `0 members written`:**
   - Do **not** assume `0 members written` means the game writes Tier-2 tables manually. Disassemble the game's callers of `newArgumentEncoderWithBufferIndex:reflection:`, `newArgumentEncoderWithArguments:`, and `newRenderPipelineStateWithDescriptor:options:reflection:error:`.
   - Many engines (e.g. NMS `createFunction`, The Forge `mtl_createShaderReflection`) rely on `MTLArgument` / `MTLStructType` / `MTLStructMember` reflection (`bufferStructType.members`, `name`, `argumentIndex`, `vertexArguments`, `fragmentArguments`) to populate their resource-binding maps. If Machlator returns `*refl = nil`, the engine silently binds nothing.

### Stage E — Kernel OOM / giant Metal allocations
- **Symptom:** the process disappears a few seconds in with no crash; `dmesg -T` shows `GpuWatchdog invoked oom-killer ... task=machlator` and `Out of memory: Killed process ... oom_score_adj:900` (Steam launches games with `oom_score_adj=900`). Machlator's log shortly before has `Large buffer: 7719.8 MiB, storage mode 0, MTLBuffer(len=...)`.
- **What is happening:** storage-mode-0 (shared) buffers are host-visible Vulkan memory; on Turnip/Linux that is shmem/dma-buf and unevictable, and `new_mtl_buffer()` also zeroes it. A 7.7 GiB request on a 15 GB handheld (plus existing GPU allocations) leaves `/proc/meminfo` `Shmem`/`Unevictable` near total RAM with `all_unreclaimable? yes`; the next page fault triggers the OOM killer. Factorio defaults to `[Video memory usage: all]` (a spoofed `Apple M3`, `Dedicated video memory size 3072 MB`).
- **Check:** `dmesg -T | grep -i oom`; `/proc/meminfo` (`Shmem`, `Unevictable`, `MemAvailable`); the `Large buffer:`/`storage mode` log lines; and the shim-side dimensions (a missing Foundation selector such as `-[NSData initWithBytesNoCopy:length:freeWhenDone:]` returns nil, leaving an uninitialized width/height that turns into a huge allocation).
- **Fixes and workarounds:** `patches/common/fixes/0001` is a generic GPU allocation guard (`alloc_guard.hpp`: refuses allocations past device limits or RAM headroom, trimming once before refusing) and `0002` implements the missing `NSData` initializer; both are in PR #155. For a title that still asks for too much, lower its video-memory / graphics preset in the game config first.

## 4. Pitfalls to never repeat

- **Never test `std::getenv("FLAG") != nullptr` for diagnostic switches:** wrappers pass unset variables as `FLAG=''`, for which `getenv` returns `""` (non-null). Always use `env_flag()` (`v && *v && strcmp(v, "0") != 0`) in C++ **and** `unset` empty vars in shell wrappers. (An empty `MACHLATOR_SWAP_CLEAR` once painted the swapchain magenta, whose Rec.709 luma is **73**, fooling the brightness probe into looking like a grey frame.)
- **Watch `snprintf` return value vs. item count:** `vn += snprintf(...)` returns bytes written, not items printed — comparing `vn < 5` stops after the first item.
- **ObjC ownership in long-lived caches:** `+[NSMutableArray array]` is autoreleased and dies when the pool drains. For cached reflection/attribute arrays owned by a `Layout` or `MlrMTLFunction`, allocate with `[[NSMutableArray alloc] init]` (owned, refcount 1) and `frameworks::cf_make_string()` (owned, refcount 1).
- **Shader cache hides lowering fixes:** any change to `air_lower_*.cpp` or `air_decode.cpp` must bump `kShaderCacheVersion` in `metal_shaders.hpp` (or test in a fresh `--data` dir) because both translated SPIR-V and fallback records are cached on disk.
- **8x8 Flash probe blind spot on dark menus:** `Flash probe` averages 64 points and prints rounded integers (`%.0f`), so a dark starfield with small UI text can read `avg 0 max 0`. Always verify dark scenes visually or with `machlator_rtdump`.
- **Gate before finishing:** run `shellcheck --severity=warning mac-experiment/tools/*.sh`, `tools/check-no-pii.sh`, verify `git -C mac-experiment/machlator status --short` is empty (0 modified files), and verify the full numbered patch series builds cleanly via `tools/build-machlator.sh --install`.
