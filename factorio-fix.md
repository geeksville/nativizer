# Implementation Plan: Generic GPU Memory Guard & Factorio Launch Fix in Machlator

**Status:** Draft plan (investigated 2026-12-24 on `odin3`, Machlator `0.5.93-dev+g8db20c3`, Factorio `2.1.28` build `88205`, AppID `427520`)
**Target codebase:** `mac-experiment/machlator/` (authored as clean `git format-patch` files under `mac-experiment/patches/common/fixes/` for upstream PRs to `K1rAQu/Machlator`)

---

## 1. Executive Summary — What Actually Happened

The earlier diagnosis saw the symptom (`Large buffer: 7719.8 MiB` → kernel OOM kill) and assumed Factorio's default `[Graphics quality: high] [Video memory usage: all]` legitimately asked Metal for a 7.7 GiB texture atlas. **Disassembling Factorio's arm64 binary proved that assumption wrong.**

The 7.7 GiB allocation (`8,094,768,512` bytes = `0x1e27c5d80`) is **garbage from uninitialized stack memory**, caused by a missing Foundation method, and then **amplified into a system-wide OOM crash** (killing Machlator *and* forcing Steam / Gamescope to reboot) because Machlator's Vulkan/Metal allocation layer does not enforce hardware limits or host-RAM headroom before calling `vkAllocateMemory`.

Both layers need fixing — and **all fixes are 100% game-agnostic** and belong upstream in Machlator:

1. **Systemic OOM Guard (the general "just work" memory fix for all games):** Enforce Vulkan/Metal buffer & image limits (`maxBufferLength`, `maxBufferSize`, `maxMemoryAllocationSize`, `maxImageDimension2D`) plus a live host-RAM headroom guard (`MemAvailable` / `device_total`) in `VkContext` and `new_mtl_buffer()` / `new_texture_plain()`. No misbehaving, buggy, or over-budget game allocation can ever drive Linux/Android into a kernel OOM storm or reboot Steam; instead the Metal call cleanly returns `nil`.
2. **Direct Root Cause #1 (`NSData`):** Implement `-[NSData initWithBytesNoCopy:length:freeWhenDone:]` (and `initWithBytesNoCopy:length:`). Its absence directly triggered Factorio's uninitialized-stack-dimensions bug.
3. **Direct Root Cause #2 (`NSBitmapImageRep` pixel decoding):** Factorio decodes **all 8,966** of its `.png`/`.jpg` assets on macOS through AppKit (`NSBitmapImageRep +imageRepWithData:` → `-bitmapData`). Today Machlator's `NSBitmapImageRep` only parses headers and returns all-zero transparent-black pixels — so once #1 is fixed, Factorio won't OOM, **but every sprite, splash screen, and icon will be invisible black** unless `NSBitmapImageRep` decodes real pixels.
4. **Follow-on Blocker (MSL front end, 7 of 110 Factorio shaders):** Support `size_t` / `spvUnsafeArray` (`msl_parser.cpp`) and matrix helper return types (`msl_to_air.cpp`) so Factorio's remaining 7 `.metal` shaders compile cleanly.


---

## 2. Forensic Evidence (Exact Root Cause Chain)

From `machlator_2026-12-23_18-12-13.log` and arm64 disassembly of `factorio.app/Contents/MacOS/factorio`:

```text
[18:12:14.432] fopen ok: '.../core/graphics/splash-screen-image.png' (rb)    # 1842x295 PNG, 754,105 bytes
[18:12:14.440] [W/MLR_OBJC] Unimplemented ObjC selector:
               -[NSData initWithBytesNoCopy:length:freeWhenDone:] (receiver 0xaaab041f0100),
               called from game vm 0x1027e6d88
[18:12:19.278] [I/MLR_MTL] Large buffer: 7719.8 MiB, storage mode 0,
               MTLBuffer(len=8094768512) from
               0x100c9fbf8 < 0x100cac530 < 0x100c49ab0 < 0x100c49844 < 0x100c47ed4 < 0x100c47b20
[18:12:27]     dmesg: GpuWatchdog invoked oom-killer -> Killed process 84278 (machlator)
               shmem:13497652kB unevictable:13686668kB all_unreclaimable? yes
```

Step-by-step trace through the disassembled binary:

1. **`0x100c07f58`** (image loader called for `splash-screen-image.png`, `1842x295`) zero-initializes only `sp+8..sp+31` (`data`, `capacity`, `size`), leaving **`sp+32` (`width`) and `sp+36` (`height`) uninitialized on the stack**, then calls the macOS image decoder `0x1027e6d24(raw_bytes, raw_len, premultiply, &out_at_sp_plus_8)`.
2. **`0x1027e6d24`** wraps the raw PNG bytes in an `NSData`:
   ```objc
   NSData *d = [[NSData alloc] initWithBytesNoCopy:bytes length:len freeWhenDone:NO];
   NSBitmapImageRep *rep = [NSBitmapImageRep imageRepWithData:d];
   ```
   Machlator implemented `+[NSData dataWithBytesNoCopy:length:freeWhenDone:]` (`frameworks_core.cpp:4689`) and `-[NSData initWithBytesNoCopy:length:deallocator:]` (`frameworks_core_extra.inl:4174`), **but never registered `-[NSData initWithBytesNoCopy:length:freeWhenDone:]`**.
3. `mlr_objc_unimplemented_sel` returns `nil` (`0`). `[NSBitmapImageRep imageRepWithData:nil]` returns `nil`. At `0x1027e6dd0` (`cbz x27, 0x1027e6f08`), Factorio's decoder skips the pixel-extraction block and returns without writing `out->width` (`[x21, #24]`) or `out->height` (`[x21, #28]`).
4. Back in `0x100c07fc0`: `ldr d8, [sp, #32]` copies those **uninitialized stack garbage `uint32`s** into the `Bitmap` struct as `width` and `height`. Because neither happens to be `0`, the `Invalid image size: %ux%u.` check at `0x100c499d4` passes.
5. **`0x100c9f820`** (`ColorBitmapMetal::makeMetalTexture` → `0x100c9fbf8`) computes `bytes = width * height * bpp` (`umull x25, w9, w8` → `8,094,768,512` = `2^7 * 19 * 3,328,441`, clearly garbage dimensions rather than `1842x295` or any power-of-two atlas) and calls:
   ```objc
   [device newBufferWithBytes:src length:8094768512 options:MTLResourceStorageModeShared]
   ```
6. **Why Machlator let it destroy the system:**
   - `vulkaninfo` on `odin3` (Turnip / Mesa 26.3.1, Adreno 830) reports `maxMemoryAllocationSize = 0xffffffff` (~4 GiB) and `maxBufferSize = 0x100000000` (4 GiB).
   - `MTLDevice.maxBufferLength` (`metal_runtime_mem_resources.inl:830`) reports **1 GiB** (`1024 MiB`).
   - Yet `new_mtl_buffer()` and `VkContext::create_buffer()` **never check `len`** against `maxBufferLength`, `maxBufferSize`, `maxMemoryAllocationSize`, or available system RAM.
   - Mesa/Turnip on Linux does **not** reject `vkAllocateMemory(8 GiB)` upfront; it creates an 8 GiB `shmem`/dma-buf GEM object, maps it, and as Machlator touches/copies pages, Linux pins **13.5 GiB of unevictable shmem** in RAM (`all_unreclaimable? yes`, despite 14 GiB of free swap), starving `gamescope` and `steamwebhelper` until `GpuWatchdog` triggers global OOM and Steam restarts.


---

## 3. Design Philosophy: How to Make Memory Protection "Just Work" for Every Game

On ARM64 Linux handhelds (Odin 3, Steam Frame) and Android phones (8–16 GB unified RAM), GPU allocations share physical RAM with the OS, compositor (`gamescope`), and Steam, **and GPU BOs (`shmem`/dma-buf/KGSL) are unevictable** — the kernel cannot swap them out. A single oversized allocation or unbounded growth in *any* game (a guest bug like Factorio's uninitialized dims, a game probing memory limits by allocating until `nil`, or a desktop-tuned game assuming 16+ GB VRAM) will lock up or OOM-kill the entire session.

A clean, general, upstream-quality design enforces **three defense-in-depth invariants** in Machlator's core Vulkan/Metal layer, with **zero game-specific hacks**:

### Invariant A — Enforce Advertised Metal & Vulkan Hardware Limits at Creation Time
- Metal requires `-[MTLDevice newBufferWithLength:options:]` / `newBufferWithBytes:` / `newBufferWithBytesNoCopy:` to return `nil` when `length > device.maxBufferLength`. (Keep Machlator's existing `0 → 16` clamp untouched for compatibility.)
- `VkContext::create_buffer()` refuses `size > max_buffer_size_` or `req.size > max_memory_alloc_size_` before calling `vkAllocateMemory()`.
- `VkContext::create_image()` refuses `width > max_image_dim_2d_` / `height > max_image_dim_2d_` (and 3D/cube/layer limits) before calling `vkCreateImage()` / `vkAllocateMemory()`.

### Invariant B — Live Host-RAM Headroom & Working-Set Guard in `VkContext::alloc_memory()`
Every GPU allocation in Machlator (`kAllocBuffer`, `kAllocImage`, `kAllocBlock`, `kAllocPool`) funnels through **one function**: `VkContext::alloc_memory()` (`runtime/graphics/vulkan/vk_context.cpp:2249`).

Before calling `vkAllocateMemory()` for any allocation `>= 8 MiB` (or whenever `device_total() + allocationSize` exceeds 75% of physical RAM — so small steady-state allocations stay zero-syscall):
1. Enforce a **hard per-allocation cap** (`max_memory_alloc_size_` and `<= 50%` of physical RAM for any single allocation unless `MACHLATOR_ALLOW_HUGE_ALLOC=1`).
2. Read `MemAvailable` from `/proc/meminfo` (using the same fast helper already used in `darwin_dispatch.cpp` / `cold_memory.cpp`, throttled to 100 ms for sub-8 MiB pressure checks and always fresh for `>= 8 MiB` requests).
3. Maintain a **minimum OS safety reserve** (`clamp(ram_total / 8, 512 MiB, 1536 MiB)` — `1.5 GiB` on 15 GB Odin 3, `1.0 GiB` on an 8 GB phone; override via `MACHLATOR_MEM_RESERVE_MIB`, `0` disables) and an optional GPU cap (`MACHLATOR_MAX_GPU_MEM_MIB`, default `ram_total - reserve`).
4. If `allocationSize + reserve > MemAvailable` (or `device_total + allocationSize > hard_gpu_cap`):
   - Call `trim_memory()` once (frees `kept_memory` buffers and empty `GpuAllocator` blocks) and re-check once.
   - If it still does not fit, log a clear rate-limited `MLR_LOGE` naming size, `MemAvailable`, `device_total()`, reserve, and return `VK_ERROR_OUT_OF_DEVICE_MEMORY`.
   - Metal's `new_mtl_buffer()` / `new_texture_plain()` / `heap_new()` already treat `false` as allocation failure, call `retry_after_freeing(...)`, and return `nil` cleanly.

### Invariant C — Defensive Null/Copy Handling in Buffer Creation
- In `dev_new_buffer_bytes()`: if `bytes == nullptr && len > 0`, fall back to zero-filled `new_mtl_buffer(self, len, opts, 0)` instead of `std::memcpy(mapped, nullptr, len)`.
- Refusing oversized `len` *before* `create_buffer()` prevents both the unevictable shmem page-fault storm and any out-of-bounds read from an undersized guest source buffer.


---

## 4. Detailed Workstreams & Exact Code Changes

All patches will be authored cleanly against upstream `8db20c3` (re-refreshed to latest `upstream/main` before starting per `.clinerules/skills/mac-on-arm-linux/SKILL.md`), exported as numbered `git format-patch` files under `mac-experiment/patches/common/fixes/`, and kept PR-ready for `K1rAQu/Machlator`.

### Workstream 1 (Core General Memory Guard): `0001-vk-enforce-device-limits-and-host-RAM-headroom-in-allocations.patch`

**Files touched:**
- `runtime/graphics/vulkan/alloc_guard.hpp` (new, header-only, host-testable)
- `runtime/graphics/vulkan/vk_context.hpp`
- `runtime/graphics/vulkan/vk_context.cpp`
- `runtime/graphics/metal/metal_runtime_mem_resources.inl`
- `tests/test_metal_logic/alloc_guard_test.cpp` + `tests/test_metal_logic/run_metal_logic_test.py`

**Exact changes:**

1. **Query & store Vulkan hardware limits in `VkContext::init()` (`vk_context.cpp:~452`):**
   - Store `max_image_dim_2d_ = props.limits.maxImageDimension2D`, `max_image_dim_3d_ = props.limits.maxImageDimension3D`, `max_image_dim_cube_ = props.limits.maxImageDimensionCube`, `max_image_array_layers_ = props.limits.maxImageArrayLayers`.
   - Query `VkPhysicalDeviceMaintenance3Properties` (`maxMemoryAllocationSize`) and, on Vulkan 1.3+, `VkPhysicalDeviceMaintenance4Properties` (`maxBufferSize`, fallback `maxMemoryAllocationSize`).
   - Store `max_memory_alloc_size_` and `max_buffer_size_` with getters `max_buffer_size()`, `max_memory_alloc_size()`, `max_image_dim_2d()`. Log once at init alongside `"Selected GPU:"` / `"Memory types"`.

2. **Add pure, host-testable guard helper `runtime/graphics/vulkan/alloc_guard.hpp`:**
   Matches Machlator's existing `tests/test_metal_logic/` pattern (`heap_rules_test.cpp`, `bake_skip_test.cpp`):
   ```cpp
   struct AllocBudgetInput {
       uint64_t request_bytes = 0;
       uint64_t max_alloc_bytes = 0;      // driver maxMemoryAllocationSize (0 = unknown)
       uint64_t device_total_bytes = 0;   // VkContext::memory_stats().device_total()
       uint64_t ram_total_bytes = 0;      // /proc/meminfo MemTotal
       uint64_t ram_avail_bytes = 0;      // /proc/meminfo MemAvailable
       uint64_t reserve_bytes = 0;        // min OS headroom to preserve
       uint64_t hard_gpu_cap_bytes = 0;   // optional explicit cap (0 = ram_total - reserve)
       bool allow_huge_single = false;    // MACHLATOR_ALLOW_HUGE_ALLOC=1
   };
   enum class AllocRefuse : uint8_t {
       kAllow = 0,
       kOverDriverLimit,
       kOverSingleAllocShare,
       kOverGpuCap,
       kUnderRamHeadroom,
   };
   AllocRefuse check_alloc_budget(const AllocBudgetInput& in);
   ```
   Policy rules:
   - `max_alloc_bytes > 0 && request_bytes > max_alloc_bytes` → `kOverDriverLimit`.
   - `!allow_huge_single && ram_total_bytes > 0 && request_bytes > ram_total_bytes / 2` → `kOverSingleAllocShare`.
   - `hard_cap = hard_gpu_cap_bytes ? hard_gpu_cap_bytes : (ram_total_bytes > reserve_bytes ? ram_total_bytes - reserve_bytes : 0)`. If `hard_cap > 0 && device_total_bytes + request_bytes > hard_cap` → `kOverGpuCap`.
   - `ram_avail_bytes > 0 && request_bytes + reserve_bytes > ram_avail_bytes` → `kUnderRamHeadroom`.
   - Default `reserve_bytes`: `std::clamp<uint64_t>(ram_total / 8, 512 MiB, 1536 MiB)` (override via `MACHLATOR_MEM_RESERVE_MIB`, `0` disables).

3. **Enforce in `VkContext::alloc_memory()` (`vk_context.cpp:2249`):**
   - Always check `max_memory_alloc_size_` (zero-cost integer compare).
   - For allocations `>= 8 MiB`, or whenever `memory_stats().device_total() + mai.allocationSize > ram_total_ * 3 / 4`:
     - Read `MemAvailable` from `/proc/meminfo` (fresh for `>= 8 MiB`, cached 100 ms for sub-8 MiB under pressure).
     - Run `check_alloc_budget(...)`.
     - On `kUnderRamHeadroom` or `kOverGpuCap`, call `trim_memory()` once and re-check once.
     - If still refused, log rate-limited `MLR_LOGE` with reason, request size, `device_total`, `MemAvailable`, reserve, and return `VK_ERROR_OUT_OF_DEVICE_MEMORY`.

4. **Enforce limits early in `VkContext::create_buffer()` & `VkContext::create_image()`:**
   - `create_buffer()`: if `max_buffer_size_ > 0 && size > max_buffer_size_`, log `MLR_LOGE` and return `false` before `vkCreateBuffer()`.
   - `create_image()`: validate `width`/`height` against `max_image_dim_2d_` (and `depth` vs `max_image_dim_3d_`, `array_layers` vs `max_image_array_layers_`) before `vkCreateImage()`.

5. **Enforce `maxBufferLength` & image dims in Metal (`metal_runtime_mem_resources.inl`):**
   - In `new_mtl_buffer()`: check `len > mtl_device_limits().max_buffer` (also intersect `mtl_device_limits().max_buffer` with `g_vk->max_buffer_size()`; allow `MACHLATOR_MAX_BUFFER_MIB` override). If exceeded, log `MLR_LOGE` with `game_callers()`, release `buf`, and return `nullptr` **immediately** (skip pointless 4× `retry_after_freeing` sleeps).
   - In `dev_new_buffer_bytes()`: if `!bytes && len > 0`, call `new_mtl_buffer(self, len, opts, 0)` instead of `memcpy` from null.
   - In `new_texture_plain()`: for non-TextureBuffer textures, if `width > max_image_dim_2d || height > max_image_dim_2d`, log dimensions + `game_callers()`, release `tex`, and return `nullptr` immediately.

**Why this "just works" for other Machlator games:**
- Games probing max allocation size by allocating until `nil` get an immediate, spec-compliant `nil`.
- Games hitting an unimplemented selector or guest bug (like Factorio's uninitialized stack dims) fail with a diagnostic `MLR_LOGE` + caller chain instead of pinning 13 GiB of unevictable shmem and rebooting Steam.
- Desktop-tuned games growing past handheld RAM hit `VK_ERROR_OUT_OF_DEVICE_MEMORY` while `>= 1.5 GiB` remains free for Gamescope/Steam/OS.

---

### Workstream 2 (Direct Root Cause of Factorio's Garbage Dimensions): `0002-frameworks-implement-NSData-initWithBytesNoCopy-length-freeWhenDone.patch`

**Files touched:**
- `runtime/frameworks/frameworks_core.cpp` (register on `g_cls_nsdata` in core so games without `register_foundation_extras` also get it)
- `runtime/frameworks/frameworks_core_extra.inl` (around line 4155, alongside `initWithBytes:length:` and `initWithBytesNoCopy:length:deallocator:`)
- `tests/test_app_extras/app_extras_test.cpp`

**Exact changes:**
- Register instance methods on `g_cls_nsdata`:
  - `-[NSData initWithBytesNoCopy:length:freeWhenDone:]`
  - `-[NSData initWithBytesNoCopy:length:]`
- Behavior (matching existing `+[NSData dataWithBytesNoCopy:length:freeWhenDone:]` at `frameworks_core.cpp:4689`):
  - Placement-new `self->bytes` (`std::vector<uint8_t>`), register `cf_data_obj_dtor`, copy `[bytes, bytes + len)` when `bytes && len > 0`, return `self`.
  - Leave the caller's raw buffer untouched (matches `dataWithBytesNoCopy:length:freeWhenDone:`'s documented safety rule: guest allocators may not be host `malloc`; Factorio passes `freeWhenDone:NO` anyway).
- Add a host unit test in `tests/test_app_extras/app_extras_test.cpp` verifying `[[NSData alloc] initWithBytesNoCopy:p length:n freeWhenDone:NO]` → `-bytes`/`-length` → `[NSBitmapImageRep imageRepWithData:]`.

---

### Workstream 3 (Real PNG/JPEG Decoding in `NSBitmapImageRep`): `0003-frameworks-decode-PNG-and-JPEG-in-NSBitmapImageRep-bitmapData.patch`

**Why this is mandatory for Factorio (and any macOS AppKit game loading images):**
- `factorio.app/Contents/data` contains **8,965 PNGs** (including 30 Adam7-interlaced PNGs, indexed/palette color type 3 at 1/2/4/8-bit, grayscale/GA types 0/4, RGB/RGBA types 2/6, up to `8192×8192`) and **1 JPEG**. Factorio's `0x100c07f58` → `0x1027e6d24` decodes **all of them** via `NSBitmapImageRep`:
  - `[NSBitmapImageRep imageRepWithData:d]` → `-colorSpace` → `-bitmapData`, `-pixelsWide`, `-pixelsHigh`, `-bitsPerPixel`, `-samplesPerPixel`.
- Currently `bitmap_rep_pixels()` (`frameworks_appkit_extra.inl:247`) allocates an **all-zero calloc buffer** ("transparent black"). Without real decoding, Factorio won't OOM once Workstream 2 lands, **but every sprite, splash screen, and icon will be invisible**.

**Files touched:**
- `runtime/frameworks/frameworks_appkit_extra.inl`
- `tests/test_app_extras/app_extras_test.cpp`

**Exact changes (zero new link-time or third-party source deps, matching `runtime/third_party/README.md`):**
1. **Linux (`dlopen` system `libpng16.so.16` and `libjpeg.so.62` — both present on Armada OS / `odin3`):**
   - **PNG via libpng 1.6 simplified API (`png_image_begin_read_from_memory`, `png_image_finish_read`, `png_image_free`):**
     - Requires **no `setjmp`**, no `PNG_LIBPNG_VER_STRING` ABI fragility, and handles every PNG variant (palette + `tRNS`, 1/2/4/8/16-bit, grayscale, Adam7 interlacing) in ~40 lines.
     - Decode to `PNG_FORMAT_RGBA` (4 samples/pixel, 32 bpp, tightly packed `bytes_per_row = width * 4`).
   - **JPEG via `libjpeg.so.62` (`jpeg_std_error`, `jpeg_CreateDecompress`, `jpeg_mem_src`, `jpeg_read_header`, `jpeg_start_decompress`, `jpeg_read_scanlines`, `jpeg_destroy_decompress`):**
     - Decode to tightly packed RGB (`samples_per_pixel = 3`, `bits_per_pixel = 24`) or RGBA (`4`, `32`).
2. **Android (`#ifdef __ANDROID__`):**
   - `dlopen("libjnigraphics.so")` and use NDK API 30 `AImageDecoder_createFromBuffer` / `AImageDecoder_decodeImage` (`ANDROID_BITMAP_FORMAT_RGBA_8888`) — decodes PNG, JPEG, BMP, GIF, WebP natively in ~40 lines.
3. **Keep metadata consistent regardless of selector call order:**
   - In `bitmap_rep_pixels()`: decode `r->encoded` via the host decoder into `r->data` and update `r->samples_per_pixel`, `r->bits_per_pixel`, `r->bytes_per_row` to match the decoded buffer.
   - Note: Factorio calls `-bitmapData` *before* `-bitsPerPixel` and `-samplesPerPixel` (`0x1027e6de8` → `0x1027e6e30` → `0x1027e6e44`), and its 8-bit converter `0x1027e7060` accepts `1`, `2`, `3`, or `4` bytes/pixel directly (`w4 = bitsPerPixel >> 3`).
   - For callers that read `-samplesPerPixel` / `-bitsPerPixel` *before* `-bitmapData`: when `read_image_header()` parses a PNG with palette (`color_type == 3`) and a `tRNS` chunk before `IDAT`, report `samples_per_pixel = 4` upfront (or decode to RGBA8 and report `samples_per_pixel = 4, bits_per_pixel = 32` for all decoded images).
4. **Add missing `NSBitmapImageRep` color-space selectors (`frameworks_appkit_extra.inl:~620`):**
   - `-[NSBitmapImageRep colorSpace]` → `[NSColorSpace sRGBColorSpace]`
   - `-[NSBitmapImageRep bitmapImageRepByRetaggingWithColorSpace:]` → `self`
   - `-[NSBitmapImageRep bitmapImageRepByConvertingToColorSpace:renderingIntent:]` → `self`
5. **Graceful fallback:** If `dlopen` fails on a stripped system, keep the existing zeroed buffer + warning so nothing crashes.


---

### Workstream 4 (Remaining 7 Factorio MSL Shaders): `0004-msl-spvUnsafeArray-and-matrix-helper-returns.patch`

From the offline `msl_bench` run over all 110 Factorio `.metal` shaders (309 ok / 11 fail across 7 shaders):

#### 4a. `size_t` template parameter & `spvUnsafeArray` (`runtime/graphics/metal/msl_parser.cpp`)
- **Affected shaders (5):** `compress-bc4-frag`, `compress-rygDXT-frag`, `compress-ycocg-dxt-frag`, `ghost-shimmer-frag`, `territory-overlay-frag`.
- **Pattern emitted by SPIRV-Cross:**
  ```metal
  template<typename T, size_t Num>
  struct spvUnsafeArray {
      T elements[Num ? Num : 1];
      thread T& operator [] (size_t pos) thread { return elements[pos]; }
      ...
  };
  ```
- **Changes:**
  - Accept `size_t`, `ptrdiff_t`, `uint64_t`, `int64_t`, `ulong`, `long`, `bool` in the integer template parameter check at `msl_parser.cpp:629`.
  - Immediately run host `msl_bench` on all 5 shaders to verify whether `spvUnsafeArray`'s body (`Num ? Num : 1` array bound + `operator[]` member methods) needs additional handling. If so, add a clean token-level lowering pass `lower_spv_unsafe_arrays()` in `msl_parser.cpp` (matching the existing `lower_metal_array_decls` / `lower_angle_texture_envs` pattern right at line 67) that drops the `spvUnsafeArray` template definition and rewrites `spvUnsafeArray<T, N> name` → `T name[N]`.

#### 4b. Helper functions returning matrix types (`runtime/graphics/metal/msl_to_air.cpp`)
- **Affected shaders (2):** `final-postprocessing-frag`, `final-postprocessing-custom-frag` (`static inline float3x3 saturationMatrix(...)`).
- **Changes:**
  - `MType` already represents matrices as `MType::Array` with `mat == true`, and `alloca_of(t)`, `i_store(fr.result, v.v)`, and `i_load(fr.result)` already support `MType::Array` (`air_t(t)` emits `[C x <R x float>]`, the exact same path already used for `MType::Struct` helper returns and local matrix variables).
  - Relax the two return-type guards (`msl_to_air.cpp:4242` and `msl_to_air.cpp:5289`) to allow `ty(t).k == MType::Array && ty(t).mat`.
  - Add synthetic unit tests for both `spvUnsafeArray` and matrix-returning helpers in `tests/test_msl/msl_test.cpp` and validate SPIR-V output with `spirv-val`.


---

## 5. Execution & Verification Order

Follow Machlator's staged bring-up discipline (`.clinerules/skills/mac-on-arm-linux/SKILL.md`):

1. **Refresh submodule base** (`git -C mac-experiment/machlator fetch upstream && git -C mac-experiment/machlator checkout upstream-main && git -C mac-experiment/machlator merge --ff-only upstream/main`) and verify our existing 4 patches apply cleanly.
2. **Implement & prove Workstream 1 (Generic Memory Guard) *in isolation* first:**
   - Author `alloc_guard.hpp` + `VkContext` + `metal_runtime_mem_resources.inl` changes.
   - Run host unit test `alloc_guard_test.cpp` covering: over driver limit, >50% RAM single alloc, under `MemAvailable` reserve, recovery after `trim_memory()`, and `MACHLATOR_MEM_RESERVE_MIB` / `MACHLATOR_MAX_BUFFER_MIB` / `MACHLATOR_ALLOW_HUGE_ALLOC` env overrides.
   - **Real negative test on `odin3` BEFORE applying Workstream 2:** install a build with *only* Workstream 1 and launch Factorio.
   - **Pass gate:** Factorio's garbage 7.7 GiB request is **refused cleanly** (`MLR_LOGE: Refused MTLBuffer of 7719.8 MiB (exceeds maxBufferLength ...) from 0x100c9fbf8...`), returns `nil`, **no kernel OOM**, `MemAvailable` stays healthy, and **Steam / Gamescope do NOT reboot**. This proves the generic memory guard works against a real catastrophic allocation.
3. **Implement & host-test Workstreams 2 & 3 (`NSData` + `NSBitmapImageRep` decode):**
   - Run `tests/test_app_extras/app_extras_test.cpp` with synthetic RGBA PNG, palette+`tRNS` PNG, and JPEG test cases verifying non-zero decoded pixels and consistent metadata.
   - Spot-check decoding on a representative sample of Factorio's actual PNGs (8-bit RGBA, 8-bit RGB, palette+`tRNS`, 1-bit gray, Adam7 interlaced, plus the 1 JPEG).
4. **Implement & offline-test Workstream 4 (MSL front end):**
   - Build host `msl_bench` and run across all **110** Factorio `.metal` shaders (320 variants).
   - **Pass gate:** **320 / 320 ok, 0 fail** (and `spirv-val` clean).
5. **End-to-end validation on `odin3`:**
   - Export all 4 patches via `git format-patch` into `mac-experiment/patches/common/fixes/` and verify clean `git am -3` on a fresh base.
   - Build unstripped `machlator` (`build_linux.py`), install to `odin3` as `machlator-dev`.
   - Launch Factorio (`427520`) via Steam:
     - Confirm `-[NSData initWithBytesNoCopy:length:freeWhenDone:]` warning is **gone**.
     - Confirm no `Large buffer: 7719.8 MiB` allocation occurs.
     - Confirm `splash-screen-image.png`, `wube-logo.png`, and sprite atlases decode with real pixels, all shaders compile without `ShaderCompilationError`, and the game reaches the main menu with normal RSS/VRAM.
   - Regression check: smoke-test one existing heavy Machlator title (e.g., Valheim or Stray) to verify the memory guard never false-positives.
6. **Final hygiene gates:**
   - `git -C mac-experiment/machlator status --short` is empty (submodule stays pristine).
   - `shellcheck --severity=warning mac-experiment/tools/*.sh` and `tools/check-no-pii.sh` pass.
   - Update `mac-experiment/patches/common/README.md`, `mac-experiment/recon/06-factorio-launch-2026-12-24.md`, and `.clinerules/activeContext.md`.

---

## 6. Risks, Edge Cases & Upstream PR Split

| Risk / Edge Case | Analysis & Mitigation |
| --- | --- |
| **False-positive refusals on memory-heavy games (CP2077, BG3, AC Shadows)** | Those create `MTLHeap`s up to ~512–850 MiB (under `maxBufferLength = 1 GiB` and `< 50%` of 15 GB RAM) and total ~4–7 GiB GPU memory (under `15 GiB - 1.5 GiB = 13.5 GiB`). Reserve `clamp(RAM/8, 512 MiB, 1.5 GiB)` + trim-and-retry + env escape hatches (`MACHLATOR_MEM_RESERVE_MIB`, `MACHLATOR_MAX_BUFFER_MIB`, `MACHLATOR_ALLOW_HUGE_ALLOC`) prevent breaking legitimate heavy titles. |
| **Deferred GPU frees lagging `MemAvailable`** | Freed `MTLBuffer`s sit in `kept_memory` / empty `GpuAllocator` blocks until reclaimed. Calling `trim_memory()` inside `alloc_memory()` (and `reap_released_resources()` in Metal's `retry_after_freeing()`) returns shmem pages to the kernel before deciding to refuse. |
| **Factorio's real Space Age sprite-atlas VRAM usage** | Factorio already sees `Dedicated video memory size 3072 MB` from Machlator's `recommendedMaxWorkingSetSize` (3 GiB cap). Once PNG decoding works, observe actual peak GPU memory during atlas packing; if `[Video memory usage: all]` legitimately grows near device RAM, Workstream 1 protects the OS cleanly and logs exact usage so we know whether any follow-up tuning is needed. |
| **Upstream PR structure** | Split into **4 independent, game-agnostic PRs** against `K1rAQu/Machlator:main`: (1) Vulkan/Metal alloc limits + host-RAM headroom guard, (2) `NSData initWithBytesNoCopy:length:freeWhenDone:`, (3) `NSBitmapImageRep` PNG/JPEG decoding via `dlopen` (`libpng16` simplified API / `libjpeg` / Android `AImageDecoder`), (4) MSL `spvUnsafeArray` + matrix helper return types. |

