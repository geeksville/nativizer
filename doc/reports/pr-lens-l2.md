# PR draft: `air` / `metal`: Track L2 — loop dynamic-index codegen & selective Turnip `uvec4` loop UBOs

- **Branch:** `geeksville/Machlator:pr-lens-l2` at `6de3ff1`, based on upstream `main` `b3499a1` (0.5.44).
- **Commits:**
  - `19431dd` `air: prove non-negative scalar allocas and fold (x * C) / C integer divides`
  - `6de3ff1` `metal: selective push-descriptor uvec4 UBOs on Turnip for loop-indexed constant arrays`
- **Status:** pushed to the fork; open the PR at https://github.com/geeksville/Machlator/pull/new/pr-lens-l2 against `K1rAQu/Machlator:main`.
- **Standalone build:** `tools/build-machlator.sh --no-patch --base 6de3ff1` → 131/131, `machlator-6de3ff1` (40 M, symbol table present).

---

## PR body

### Summary

Two general AIR→SPIR-V / Turnip codegen improvements found by profiling Len's Island's
200-iteration per-vertex grass loop (`_BendData[200]` / `_BendDataSquare[200]`, Unity
2021.3 Built-in Forward, 105M loop iterations/frame across RP#20 + RP#3 on Odin 3):

1. **`is_nonneg()` now proves non-negative non-escaping scalar allocas** (`msl_to_air`
   lowers MSL loop counters as Function-storage allocas), so dynamic constant-buffer GEPs
   use Turnip's 32-bit unsigned `ldg.a.u32` path instead of a 64-bit signed BDA carry chain.
   This also folds **`(x * C) / C -> x`** for non-zero integer constants `C != -1`, removing
   a ~20-instruction software integer divide per pixel in Unity HLSLcc instanced shaders
   (`fs:71b6d408b30f`).
2. **Selective push-descriptor UBOs on Turnip** (`ubo_cbuffers_dyn_only()`): only
   `constant [[buffer(0..7)]]` slots with a 16-byte-strided dynamically indexed vec4 load
   **inside a loop** get a `kUboSet` uniform block, declared as `uvec4[kUboWords/4]`
   (`ArrayStride 16`) and loaded with a single 128-bit `OpLoad<uvec4>` (clamped via `UMin`),
   which Turnip lowers to `ldc.u.offset0.4.imm.base2` into shared registers. Simple shaders
   emit zero UBO bindings and zero push-descriptor updates; Qualcomm's proprietary driver
   path is unchanged.

Measured on Odin 3 (Adreno 830, 1100 MHz, 100% GPU, Len's Island 1080p boot screen,
`TU_DEBUG=perf,sysmem`): **23.27 → 24.86 FPS (+6.8%)**, `stats.pipe` **24.3 → 25.8**,
`u_trace` **42.80 → 40.09 ms/frame (−2.71 ms)**, `RP#20` **14.12 → 12.75 ms (−9.7%)**,
`RP#3` **10.00 → 9.02 ms (−9.8%)**. Combined with the Armada Turnip `HYBRID` autotune
(Len's Island 16.25 → 24.86 FPS, **+53.0%**), and **Stray** stays at **35.03 FPS**
(28.6 ms/frame, zero regression; only 7.8 UBO pushes/frame).

### Problem

- **`dyn_signed = true` on every MSL loop counter.** `msl_to_air` compiles `for`/`while`
  counters (`int u_xlati9 = 0; ... u_xlati9 += 1;`) as local `alloca`s. `AirLowering::is_nonneg()`
  had no rule for `LOAD`, so every `constant`-buffer GEP indexed by such a counter was marked
  signed. Turnip then emitted `OpSConvert` + 64-bit signed carry-add (`cmps.u.lt`, `ashr.b`,
  `cov.u16s32`, `2× add.u`) per iteration instead of `ldg.a.u32 g[base + off32]`. (Note:
  `bv.guard_mask` is a runtime SSA `OpSelect(valid, 0xFFFFFFFF, 0x3FFF)`, so clearing
  `dyn_signed` from a compile-time mask is not possible; the missing `LOAD` proof was the
  actual root cause.)
- **Loop-indexed constant arrays go through global `ldg`.** Turnip UBOs (`kUboSet`) were
  disabled because ~1,500 push-descriptor updates/frame regressed Lies of P simple draws,
  and the existing UBO path only handled `dyn == 0` (constant offsets). For a shader
  reading `_BendData[u].xyz/.w` and `_BendDataSquare[u].xz/.ww/.y` 200× per vertex, global
  loads forced `(rpt5)nop` + `(sy)` stalls and `ecsos_SY=113`.
- **Unfolded `(x * 6) / 6`.** Unity HLSLcc instanced shaders emit `u_xlati0 = u_xlati0 * 6;
  ... arr[u_xlati0 / 6]`. Machlator lowered the divide to `OpSDiv`; Turnip compiled it to a
  ~20-instruction software divide per pixel (`fs:71b6d408b30f`: `ic=106`, `nc=68`, `ru=6`).

### Solution

**Commit `19431dd` — `air_lower_memory.cpp`, `air_lower_ops.cpp`, `metal_shaders.hpp`:**

- In `AirLowering::is_nonneg()`: track non-escaping `<=32`-bit integer allocas that only see
  direct `LOAD`/`STORE`; optimistically mark them non-negative and clear any alloca whose
  stored values are not all proven non-negative (existing fixed-point loop; loop induction
  variables like `u_xlati9 = 0; u_xlati9 += 1` converge to non-negative). Use that in the
  existing `LOAD` case.
- In `AirLowering::lower_binop()`: for integer `UDiv`/`SDiv` by a non-zero constant
  `C != -1`, trace a direct single-block scalar alloca `store → load` pair and fold
  `(x * C) / C -> x` when the operand widths match. `kShaderCacheVersion` **70 → 71**.

**Commit `6de3ff1` — `air_lower*.{hpp,cpp}`, `air_module.hpp`, `metal_shaders.{hpp,cpp}`,
`metal_runtime_core_bindless.inl`, `metal_runtime_rec_render_encoder.inl`, `vk_context.cpp`:**

- Add `ubo_cbuffers_dyn_only()` (Turnip only; `set_ubo_cbuffers_dyn_only(g_vk->ubo_cbuffers() && g_vk->is_mesa_turnip())`),
  flagged with cache variant bit **16384** (`_q<mask>`).
- In `declare_ubo_blocks()` selective mode: identify constant `[[buffer(0..7)]]` slots with a
  dynamically indexed GEP inside a loop whose dynamic strides are all multiples of 16 bytes
  and that are read as 4-component 32-bit vec4 loads; declare a UBO block only for those
  slots. The block is `uvec4[kUboWords/4]` (`ArrayStride 16`, `NonWritable`).
- In `emit_root_load()`: for selective mode, emit one `OpLoad<uvec4>` -> `ldc.u.4` for
  provably 16-byte-aligned dynamic vec4 loads (`guarded_dyn_align16` + `off % 16 == 0` +
  `words == 4`), clamped to `kUboWords/4 - 1` via `UMin`. Constant-offset loads stay on the
  existing preamble PhysicalStorageBuffer path (already hoisted once per wave).
- `vk_context.cpp`: enable `VK_KHR_PUSH_DESCRIPTOR_EXTENSION_NAME` on Turnip as well as
  Qualcomm (`driver_is_qualcomm_ || driver_is_turnip_`). Qualcomm behavior is otherwise
  unchanged (`ubo_cbuffers_dyn_only()` is false there); simple shaders on Turnip emit no UBO
  bindings and no push-descriptor updates. Adds a one-time warning if a bound buffer address
  is not 16-byte aligned (Metal `MTLBuffer` allocations are 256-byte aligned and
  `setVertexBytes` copies are 64-byte aligned; 0 warnings in testing).

### Validation on Odin 3 (Adreno 830, 1100 MHz, 100% GPU, Len's Island 1080p boot screen)

| Run | Session | `Frame pacing` | `stats.pipe` FPS | `u_trace` frame ms | `RP#20` ms | `RP#3` ms | Notes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| Baseline (`sysmem`) | `20261220-234348` | 23.27 FPS (43.0 ms) | 24.3 | 42.80 | 14.124 | 9.995 | 59 instr loop, `2× ldg.u32`, `bda64=3`, `ecsos_SY=113` |
| `is_nonneg` allocas only | `20261221-000856` | 23.59 FPS (42.4 ms) | 24.3 | 42.23 | 13.693 (−0.43) | 9.477 (−0.52) | 55 instr loop, `2× ldg.a.u32`, `bda64=0` |
| Scalar `uint[]` loop UBO *(discarded prototype)* | `20261221-001353` | 13.58 FPS (73.7 ms) | 14.2 | — | — | — | 132 instr loop, `8× ldc.u.4` + `12× sel.b32` per vec4 — proves `uvec4[]` is essential on Turnip |
| **Both commits** (clean build) | `20261221-003150` | **24.86 FPS (40.2 ms, +6.8%)** | **25.8 (+6.2%)** | **40.09 (−2.71)** | **12.749 (−1.38 / −9.7%)** | **9.017 (−0.98 / −9.8%)** | 57 instr loop, `2× ldc.u.4`, `ecsos_SY=34`, 360 UBO pushes/f (1,310 skipped), 0 unknown, 0 align warnings; `fs:71b6` `ic 106→64`, `nc 68→41`, `ru 6→5` |
| **Stray** regression (`1332010`) | `20261221-003436` | **35.03 FPS (28.6 ms)** | 45.7 *(mangoapp flip-inflated)* | — | — | — | **Zero regression** vs 34.06–34.31 FPS in L1; only **7.8 UBO pushes/frame** (81.9 skipped), 0 unknown, 0 GPL failures, 0 AIR fallbacks |

The validation above was measured on `42dcb28` (0.5.38) with the same two changes; this PR
branch is rebased onto `b3499a1` (0.5.44) and its standalone build (`machlator-6de3ff1`,
131/131) passes. `RP#20`/`RP#3` still share the 200-iteration per-vertex loop; the remaining
~21.8 ms across those two passes is the game's unconditional ALU/SFU (`sqrt`/`rsq`/`rcp` ×
~105M iterations/frame).

### Which kinds of games benefit, and which do not

**Expected to benefit**

- Unity (HLSLcc / MSL-from-source) games with **dynamically indexed `constant` arrays inside
  per-vertex or per-pixel loops** (grass/foliage wind grids, skinning/blend-shape tables,
  per-instance material tables) — especially when the loop index is a simple non-negative
  counter. Len's Island is the reference case.
- Games with Unity HLSLcc **instanced** shaders emitting `(x * C) / C` index arithmetic
  (`fs:71b6d408b30f` family) benefit from the fold regardless of driver (saves a software
  divide per pixel).
- The non-negative alloca proof helps every driver (32-bit unsigned address arithmetic).

**Neutral or little benefit expected**

- Games with no loop-indexed `constant` arrays: the selective UBO analyzer declares no
  slots, so there are zero extra push descriptors (Stray: 7.8/frame total; baseline simple
  draws unchanged). The alloca proof adds only translator compile-time bookkeeping.
- Qualcomm proprietary Vulkan driver: `ubo_cbuffers_dyn_only()` is false, so the UBO path
  is unchanged; only the general `is_nonneg` / `(x*C)/C` improvements apply.

### Measurement records (nativizer repo)

- Full analysis and Track L1/L2 context: `doc/plans/lens-optim.md`.
- Structured results: `artifacts/perf-capture/track-l2-validation.json`.
- Sessions: Len's Island `20261220-234348-len-s-island` (baseline),
  `20261221-000856-len-s-island` (L2.1), `20261221-001353-len-s-island` (discarded scalar
  UBO), `20261221-002547-len-s-island` (IR3), `20261221-003150-len-s-island` (final clean
  build); Stray `20261221-003436-stray` (regression check).

### Checklist

- [x] Rebased onto upstream `main` `b3499a1` (0.5.44)
- [x] Two focused commits (`19431dd`, `6de3ff1`) on `geeksville/Machlator:pr-lens-l2`
- [x] Standalone build (`--no-patch`) in the Machlator cross image: 131/131, `machlator-6de3ff1`
- [x] Tested on AYN Odin 3 (Adreno 830): Len's Island + Stray regression check
- [x] `kShaderCacheVersion` bumped 70→71 for the unconditional translation changes; selective
      UBO path has its own cache variant bit (16384)
- [x] Qualcomm proprietary driver path unchanged (`ubo_cbuffers_dyn_only()` false)
- [ ] Open PR against `K1rAQu/Machlator:main`

