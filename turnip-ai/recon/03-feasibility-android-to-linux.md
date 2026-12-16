# Feasibility: building Gungnir for regular Armada ARM Linux

**Verdict: yes — and the work is a build-config port plus a small, well-bounded
integration, not a rewrite.** The value Gungnir adds lives in the *portable* part
of Mesa (Turnip's Vulkan + IR3 + NIR + the shared Vulkan runtime); the parts that
are Android/KGSL-specific are compile-gated off on Linux and can be ignored.

## Evidence

1. **The patch applies to a Linux-capable Mesa tree.** In this repo,
   `artifacts/mesa` is Mesa `27.0.0-devel` (`f97e74e`, a Linux clone that already
   carries the freedreno submit/ring use-after-free fix). Running
   `git apply --check turnip-ai/gungnir/patches/0001-gungnir-0.03-alpha-adreno-830.patch`
   there returns **exit 0** with only tiny line offsets (≤5 lines). No rejects.
   Gungnir's base is `cad5ef5`; `f97e74e` is close enough that the hunks still fit.

2. **The Android-only files are meson-gated.** `src/freedreno/vulkan/meson.build`
   compiles `tu_knl_kgsl.cc` only for KGSL; msm builds compile
   `tu_knl_drm_msm.cc` + `tu_knl_drm.cc` instead. `src/util/u_gralloc/meson.build`
   gates on `dep_android`/`dep_android_ui`/`dep_android_mapper4`, and
   `vk_android.c` + `android_stub/cutils/native_handle.h` are Android-stub-only.
   So Gungnir's 8 Android files (`tu_knl_kgsl.cc`, `u_gralloc*`, `vk_android.c`,
   `native_handle.h`) never enter a Linux build.

3. **Armada already does exactly this build.** `packages/mesa/turnip-flatpak.sh`
   is a Turnip-only meson invocation for `-Dfreedreno-kmds=msm
   -Dplatforms=x11,wayland`, and `packages/mesa-android/` proves the same tree
   also builds for Android. Gungnir is the Android variant of a thing Armada
   already ships for Linux.

4. **A user-driver slot exists** (`~/.local/share/armada/turnip/<name>/`) that
   takes a glibc `libvulkan_freedreno.so` with no root and no image change
   (`02-armada-driver-integration.md`), so the first proof of concept does not
   need an OS rebuild.

## The port: what changes vs. Gungnir's own build

| | Gungnir (Android) | Target (Armada Linux) |
| --- | --- | --- |
| Toolchain | Android NDK r29 (bionic) | Armada's Fedora builder, `gcc`/glibc (`packages/toolchain.env`, pinned by digest) |
| `-Dplatforms` | `android` | `x11,wayland` |
| `-Dandroid-stub` | `true` | (unset) |
| `-Dfreedreno-kmds` | `kgsl` | **`msm`** |
| `-Dvulkan-drivers` | `freedreno` (`-Dvulkan-beta=true`) | `freedreno` |
| `ARMADA_MARCH` | `-march=armv8.4-a+crc+lse+dotprod+fp16 -fno-plt` | `-march=armv8.2-a+fp16+dotprod+i8mm -mtune=cortex-a78` (or Gungnir's; A830 supports both) |
| Link deps | bionic, no `libc.so.6` | glibc; must pass Armada's `check_flatpak_portable` only for the flatpak variant |
| Packaging | AdrenoTools zip (`meta.json` + `.so`) | Armada user-driver folder (`meta.json` + `.so`) |

Gungnir's `scripts/build.sh` is NDK/AdrenoTools-specific and is **not** reused;
the build inputs that matter are the **patch** and the **meson flags**, both of
which are portable.

## Deliberate simplifications for v0

- **Do not port the KGSL hunks to msm.** `tu_knl_kgsl.cc` (28 hunks) is the
  largest chunk and is about the Android KGSL UAPI; Armada uses the msm DRM UAPI
  with different ioctls. Treat KGSL work as out of scope unless a specific
  behaviour is missing on msm (revisit only if a Gungnir win is traced to a
  `tu_knl` change).
- **Keep the Android-only files in the patch** (they compile out); only prune them
  if a Linux build/CI complains. Pruning is a packaging step for an upstream MR,
  not a prerequisite for the local experiment.
- **De-duplicate against Armada's patch series.** Gungnir and Armada both touch
  A8xx occlusion/LRZ/UBWC/autotune. Apply Gungnir's portable hunks on top of a
  tree that already has Armada's patches (or vice-versa) and resolve overlaps, so
  we measure Gungnir's *delta*, not a double-applied or reverted fix.

## Concrete risks / open questions

- **Mesa version skew.** Armada bases on **26.3.1**; Gungnir on **27.0-devel**.
  Gungnir's patch fits a 27 tree here, but may not fit 26.3.1 cleanly. Two
  options: (a) build a **27.0-devel Turnip** as a standalone user driver (the ICD
  loader permits a different driver version — this is the *low-risk* path, since
  it needs no OS package and no change to the system Mesa), or (b) backport the
  portable hunks onto 26.3.1 to match the system. Start with (a).
- **`cs_shared_mem_size` 64 K is applied broadly** (gen6…a8xx) in Gungnir's
  devinfo change. On non-A830 Adreno it is untested; for A830 (Odin 3) it is the
  target. Keep it, but scope any failure triage to it.
- **Missing symbols / versioned deps.** A 27 driver may need newer `libdrm`,
  Wayland/XCB or Vulkan loader symbols than Armada's runtime provides. The
  `armada-game-launch` code path tolerates an unloadable pick (logs and uses the
  default), and `armada-flatpak-drivers`/`ldd -r` catch it — so a broken build
  degrades safely rather than bricking launches.
- **Shader-cache identity.** Use Armada's `turnip-build-id.sh` scheme (or the
  driver's own `-Dtu-build-id`) so switching drivers per game does not invalidate
  caches unpredictably and vkd3d caches stay per-driver.
- **Gungnir is alpha / one device.** Its wild claims (2×–6×) are for a Switch
  emulator on A830; the plan must **measure on real Armada titles** before
  repeating any number.

## Conclusion

The build is feasible with the tools already in this repo (the Fedora builder on
the device, the pinned Mesa clone, the Gungnir patch). The critical path is:
**(1)** produce a glibc/msm Turnip from the patched source, **(2)** drop it into
`~/.local/share/armada/turnip/`, **(3)** select it per game via
`games.<appid>.turnipDriver`, **(4)** A/B it against the system `stable` driver on
real games with the repo's measurement harness.
