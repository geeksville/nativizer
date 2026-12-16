# Armada OS per-app graphics-driver integration

Sources: `github.com/armada-os/armada` (`main`) — `system_files/usr/lib/armada/
armada_turnip.py`, `system_files/usr/libexec/armada/armada-game-launch`,
`system_files/usr/share/armada/{game-tweaks.json,env-presets.json,flatpak-override}`,
`packages/mesa/**`. This is the exact mechanism a Gungnir-for-Linux Turnip has to
plug into, so the plan can target it instead of inventing a parallel path.

## 1. Yes — there is a per-app Turnip picker, and it accepts user drivers

`armada_turnip.py` enumerates drivers for the UI (`list_drivers(home)`):

- **System drivers**: `/usr/share/armada/turnip/<name>/` — each has `variant.json`
  (`label`, `version`), `icd.{aarch64,x86_64,i686}.json`, `aarch64/libvulkan_freedreno.so`,
  and optionally `flatpak.aarch64.json`. Default id is **`stable`** (label "Stable").
- **User drivers**: `~/.local/share/armada/turnip/<name>/libvulkan_freedreno.so`
  (shown as **`user:<name>`**), plus an optional `meta.json` carrying `name` and
  `mesaVersion` for the label/version. **This is the drop-in path for a custom
  driver** — no root, no image change.

`is_arm64_glibc(path)` accepts a user driver only if the file is **ELF64, AArch64
(`e_machine == 0xB7`), and links `libc.so.6`** — i.e. a **glibc Linux** build. An
Android build is explicitly rejected (that is why Gungnir's zip can't be used raw).

## 2. How the choice is stored and applied

- **Stored** per game in `/etc/armada/game-tweaks.json` →
  `games.<appid>.turnipDriver = "<name>"` or `"user:<name>"`. The Decky plugin
  (`decky/armada-control`) reads/writes it; `armada_game_tweaks.py` merges
  defaults (`/usr/share/armada/game-tweaks.json`) with overrides
  (`/etc/armada/game-tweaks.json`), and `armada-game-tweaks dump|get` exposes it.
- **Applied** by `armada-game-launch %command%` (the standard Armada launch
  option prefix), which every Armada game launch passes through:
  - `turnip_pick(settings)` returns the picked id (or `None` for the default);
  - `apply_turnip(settings)` writes the driver's manifests into **`VK_DRIVER_FILES`
    and `VK_ICD_FILENAMES`** (skipped if the user already set them), and moves
    `VKD3D_SHADER_CACHE_PATH` to a per-driver cache dir (so vkd3d-proton keeps its
    one cache per driver);
  - for user drivers, `turnip_manifests()` **writes the ICD manifest itself**
    (`$XDG_CACHE_HOME/armada-turnip/<name>.json`, `api_version` `1.4.0`, absolute
    `library_path`), because driver zips often ship a relative-path manifest;
  - for **Flatpak** apps it injects `flatpak run --env=VK_DRIVER_FILES=… --filesystem=…:ro`
    options instead (the global flatpak override at
    `/usr/share/armada/flatpak-override` sets `VK_DRIVER_FILES` and
    `__GLX_VENDOR_LIBRARY_NAME=armada` for all runtimes with `GL.host`).
- x86 (Proton/FEX) games keep the **guest** Turnip (`GUEST_TURNIP_MANIFESTS`,
  `/usr/share/vulkan/icd.d/freedreno_icd.{x86_64,i686}.json`).

## 3. The generic env-variable path (no special driver folder)

The Decky UI also renders **env presets** from
`/usr/share/armada/env-presets.json`. It already lists
**`MESA_LOADER_DRIVER_OVERRIDE`** (example value `zink`) and
**`MESA_VK_WSI_PRESENT_MODE`** among others, and per-game env is stored under
`games.<appid>.env` (applied by `armada-game-launch` last, so it wins). So even
without a driver folder, a Turnip build can be selected per app with
`VK_DRIVER_FILES`/`VK_ICD_FILENAMES` (a preset that would be worth adding).

## 4. Armada already builds a Linux Turnip (and much more)

`packages/mesa/` builds Mesa from the Fedora SRPM (`BASE.env`: `mesa-26.3.1-1.fc46`,
`SOURCE_URL` = `mesa-26.3.1.tar.xz`) targeting the `fedora:44` ABI, with
`ARMADA_MARCH="-march=armv8.2-a+fp16+dotprod+i8mm -mtune=cortex-a78"`
(`packages/toolchain.env`, builder image pinned by digest).

- **Turnip-only meson args** (`packages/mesa/turnip-flatpak.sh`):
  `-Dgallium-drivers= -Dvulkan-drivers=freedreno -Dfreedreno-kmds=msm
  -Dplatforms=x11,wayland -Dglx=disabled -Degl=disabled -Dgbm=disabled
  -Dopengl=false -Dllvm=disabled -Ddisplay-info=disabled -Dspirv-tools=disabled`.
- `build_turnip()` produces `<out>/<name>/aarch64/libvulkan_freedreno.so` +
  `icd.aarch64.json` → `flatpak.aarch64.json`, i.e. exactly a driver folder.
- `turnip-build-id.sh` computes a stable shader-cache identity from inputs.
- Armada's **own patch series** `packages/mesa/patches/0001..0030` overlaps with
  Gungnir's goals, including: `0010-tu-autotune-lower-gmem-bandwidth-multiplier`,
  `0016-freedreno-a8xx-wait-for-zpass-sample-counts`,
  `0017-freedreno-a8xx-rb-done-ts-after-each-draw`,
  `0020-tu-a8xx-reset-lrz-cntl-after-lrz-flush`,
  `0011/0012-tu-z-mutable-ubwc*`, `0030-tu-apply-the-ubwc-coherency-quirk-to-a7xx-gen2`,
  `0019-tu-ir3-assume-speculatable-loads`, `0026-tu-skip-flush-invalidate-of-host-coherent-memory`.
  ⇒ This is an **integration** problem, not a from-scratch port: some of Gungnir's
  fixes may already be present (and must be de-duplicated), and Armada's review
  bar (PATCHES.md provenance, `Generated-by: LLM`) is the template to follow.
- Armada also ships **`packages/mesa-android/`** (Turnip for Waydroid, with
  `0001-tu-gmem-for-shared-ubwc-attachments.patch`) — proof the same tree builds
  for both. Our build should reuse Armada's kernel/msm patch set for correctness.

## 5. What "build it for regular Armada Linux" therefore means

1. Produce `libvulkan_freedreno.so` as **glibc / aarch64 / msm / X11+Wayland**,
   from a patched Mesa (Gungnir's Turnip hunks + Armada's msm/dev patches).
2. Lay it out as a **user driver** `~/.local/share/armada/turnip/gungnir/meta.json`
   (+ `libvulkan_freedreno.so`) so `armada_turnip.py` lists it and
   `armada-game-launch` applies it — selectable **per game in the Armada UI**.
3. (Later) promote it to a **system driver** under `/usr/share/armada/turnip/<name>/`
   via an Armada package, once it is vetted — matching `packages/mesa/` conventions.
