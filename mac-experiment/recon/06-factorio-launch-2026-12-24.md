# Factorio (427520, macOS depot) on the 0.5.93 base — 2026-12-24

Device: Odin 3 (Armada OS, 8 cores / 15 GB RAM, Adreno 830, Turnip, Game Mode).
Game: `factorio.app` 2.1.28 (build 88205, mac-arm64, steam, space-age), appid `427520`, compat
tool `machlator-dev`. Data dir `/run/media/armada/sd512/steamapps/compatdata/427520/machlator`.

## Before the update (0.5.49-dev+g2439b49, run 2026-12-23 18:03)

Crashed ~0.15 s into Metal init with a **shader compile error**, the first shader that did not
parse being `__core__/graphics/shaders/splash-screen-background-frag.metal`:

```
[E/MLR_MTL] newLibraryWithSource: MSL compile error #1 (len=1004, 0 define(s), entry main0):
  33:20: call of an expression that is not a function name; the line: d = fast::clamp(1.0 - d, 0.0, 1.0);
libc++abi: terminating due to uncaught exception of type ShaderCompilationError: Failed to compile Metal
  library __core__/graphics/shaders/splash-screen-background-frag.metal.
```

The MSL front end of 0.5.49 did not know the `fast::` / `precise::` namespace qualifiers on math
builtins; upstream `972dc40` ("Metal source: more of the language, and less compiled", between
0.5.49 and 0.5.93) added them (`msl_parser.cpp` strips `precise::`/`fast::`). Rebuilding
`machlator-dev` on 8db20c3 (0.5.93, + our 4 rebased patches) fixes this shader (verified offline).

## After the update (0.5.93-dev+g8db20c3, run 2026-12-23 18:12)

Launch passes shader #1–#4 (`MSL: 4 libraries compiled`), Steam init (`SteamClient023` wrapped,
SteamID cached, `SteamAPI_Init` OK), Metal init (`Initialised Metal:[1] Apple M3 (Machlator
Adreno 830)`, 1920×1080, 120 Hz), audio (AAudio 44100 Hz), fonts, splash-screen-image and
wube-logo.png loading, and then is **OOM-killed by the kernel** at 18:12:27, ~8 s after:

```
[I/MLR_MTL] Large buffer: 7719.8 MiB, storage mode 0, MTLBuffer(len=8094768512) from
  0x100c9fbf8<0x100cac530<0x100c49ab0<0x100c49844<0x100c47ed4<0x100c47b20
```

dmesg (`dmesg -T`):

```
[Wed Dec 23 18:12:27 2026] GpuWatchdog invoked oom-killer: gfp_mask=0x140cca(GFP_HIGHUSER_MOVABLE|__GFP_COMP), order=0, oom_score_adj=200
[Wed Dec 23 18:12:27 2026] ... global_oom, task=machlator, pid=84278
[Wed Dec 23 18:12:27 2026] Out of memory: Killed process 84278 (machlator) total-vm:9295544kB, anon-rss:16kB, file-rss:1152kB, shmem-rss:0kB, oom_score_adj:900
```

Why this kills it:

- Factorio's default graphics options on this device are `[Graphics quality: high] [Video
  memory usage: all] [DXT: high-quality]` (Factorio's own log; the device is reported as
  `Apple M3 (Machlator Adreno 830)`, `Dedicated video memory size 3072 MB` =
  `recommendedMaxWorkingSetSize`). During graphics init it asks Metal for a **7.7 GiB buffer**
  (`MTLBuffer(len=8094768512)`, storage mode 0 = Shared).
- On Turnip/Linux, shared (host-visible) Vulkan memory is shmem (`memfd`/dma-buf) and
  unevictable; `new_mtl_buffer()` also zeroes it (`memset`, `metal_runtime_mem_resources.inl`).
  By 18:12:21 the kernel already reported `shmem:11918232kB` / `unevictable:11624536kB` with
  `Free swap` still 14 GB but `all_unreclaimable? yes`; at 18:12:27 GpuWatchdog faulted in a
  swap page, triggered the OOM killer and — Steam launches games with `oom_score_adj=900` —
  `machlator` was the victim. The game never reached a frame.
- This is not a shader/MSL problem; it is a 7.7 GiB allocation on a 15 GB handheld. Possible
  next steps: lower Factorio's `video-memory-usage`/graphics preset in its `config.ini`
  (the game writes it later in startup, after this allocation) or have Machlator cap/answer
  differently for Factorio (e.g. a `runtime/profiles/` entry).

## Still-open MSL front-end gaps (would hit after the memory issue)

Offline bench (`tests/test_msl/msl_bench_main.cpp`, built on the host with clang++ against
`8db20c3` + the 4 rebased patches) over all **110** `*.metal` files of the depot
(3 function-constant variants each, 320 entries): **309 ok, 11 fail**, in 7 shaders:

| Shader(s) | Error |
| --- | --- |
| `compress-bc4-frag`, `compress-rygDXT-frag`, `compress-ycocg-dxt-frag`, `ghost-shimmer-frag`, `territory-overlay-frag` | `front end: 11:22: only type and integer template parameters are supported` — the HLSLcc-generated `template<typename T, size_t Num> struct spvUnsafeArray`; `msl_parser.cpp` accepts only `int`/`uint`/`short`/`ushort`/`uchar`/`char` template parameters, not `size_t` |
| `final-postprocessing-frag`, `final-postprocessing-custom-frag` | `31:1: helper functions returning float3x3 are not supported` — `msl_to_air.cpp` rejects helper return types that are neither void, scalar/vector (`is_num`), struct, nor a handle; a matrix (`MType::Array` with `mat=true`) is refused |

`splash-screen-background-frag` and all other 103 shaders compile cleanly on the new base.
