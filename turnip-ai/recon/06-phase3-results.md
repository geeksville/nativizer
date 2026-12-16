# Phase 3 results — Enshrouded smoke on `user:gungnir` (2026-12-15)

Goal: prove the game **runs and renders** on the Gungnir driver (before any FPS
claim). Launched via Steam (`steam -applaunch 1203620`), which uses Armada's
global launch option `/usr/libexec/armada/armada-game-launch %command%`.

## Result: PASS

| Check | Evidence |
| --- | --- |
| Driver applied (top level) | proc env carries `VK_DRIVER_FILES=/var/home/armada/.cache/armada-turnip/gungnir.json:…` |
| Driver applied (in-container) | pressure-vessel procs carry `VK_DRIVER_FILES=/usr/lib/pressure-vessel/overrides/share/vulkan/icd.d/gungnir.json` |
| Driver visible to the game | `enshrouded.log`: `[options] no default render settings found for graphics device 'Turnip Adreno (TM) 830'` |
| Rendering works | `[renderer] isReadyForRendering = true`; `[rendering] pending scene render finished flags: { ModelLoader, Weather, VoxelMeshing, BrickTree, WaterBrickTree, WorldSdf }` |
| Stable soak (~4 min) | 7 `enshrouded.exe` procs steady, GPU pinned **1100/1100 MHz**, log advancing, **0 core dumps**, ~3 GB RSS |
| Load path | `AppId=1203620 → SteamLinuxRuntime_4-arm64 (pressure-vessel) → armada-proton-11.0-20261203-6.bak → enshrouded.exe` (Windows depot under Proton; winevulkan → Turnip) |

Benign log noise only (Proton/registry): `Query size of value 'Update Revision'…
failed`, `EnableNonClientDipScaling failed 0x78`, `IORing not available`.

Environment notes from the run: MangoHud (`mangoapp`) is active (Armada Gamescope
injects it); `XDG_RUNTIME_DIR` is **empty over SSH**, so gamescope's `stats.pipe`
is not directly readable remotely — an FPS source for Phase 4 needs a launch-option
route.

## Operator note (affects Phase 4, not this smoke)

The operator had to **change settings mid-run, forcing shader recompilation**, so
**this run's timings must not be used as a benchmark number**. It does confirm the
cold-shader-cache path works: a driver switch changes Turnip's `tu-build-id`, so
each driver starts with a **cold shader cache** and its first run has
compilation stalls.

**Implication for the A/B:** give each driver a warm-up (a throwaway run, or a
generous `--ignore-start`), and only compare **warm** runs. Combined with the
~1 min the operator needs to reach the scene, use **`--ignore-start 60`** as a
floor and discard any run where shaders were still compiling.

## Phase 3 checklist status

- [x] `vulkaninfo` shows the Gungnir build (Phases 1–2).
- [x] **Real game renders on the driver** (Enshrouded, this run).
- [x] ~4 min soak, no hang/crash/cores, GPU under load.
- [ ] **zink/OpenGL** title smoke (nativizer's Java/LWJGL games) — follow-up; a GL
      smoke needs a display (gamescope), not reachable over SSH.
- [ ] `TU_OQ_NO_WFI=1` hang-reproduce (proves Gungnir's OQ default is load-bearing)
      — optional; run deliberately, expect a KGSL hang.
- [ ] Longer soak (10 min) + RSS trend for the leak check — fold into Phase 4.

## Next: Phase 4 (measured A/B)

Drivers: **`stable` (Mesa 26.3.1)** vs **`user:armada-turnip`** (vanilla 27) vs
**`user:gungnir`**. Each: warm-up (discard), then a timed window with
`--ignore-start 60`, same scene/route/duration. Measurement route TBD — likely
deploy `nativizer` and use it as the launch-option wrapper
(`nativizer --measure --ignore-start 60 %command%`) so FPS/power/RAM are captured.
