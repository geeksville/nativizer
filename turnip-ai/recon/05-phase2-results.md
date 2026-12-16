# Phase 2 results — per-app driver selection (2026-12-15)

Executed on the Odin 3. Target game: **Enshrouded** (appid **1203620**, build
**27410447**, 52.6 GB, fully installed). It is a Windows/D3D title run through
Proton, and its log shows a **real Vulkan path** — `[graphics] Creating Vulkan
Device… Adreno (TM) 830` — i.e. winevulkan → host Turnip, not vkd3d/DXVK. That is
exactly the code Gungnir tunes.

## 1. Installed the driver as a user driver ✅

`scripts/install-armada-driver.sh` copied the Phase-1 build to
`~/.local/share/armada/turnip/gungnir/{libvulkan_freedreno.so, meta.json}`.
Armada now lists three drivers (`armada_turnip.list_drivers`):

```
            stable  Stable 26.3.1
user:armada-turnip  Armada Experimental 27.0.0-devel
      user:gungnir  Gungnir (0.03 port) 27.0.0-devel
```

## 2. Selected it per game ✅

`scripts/per-game-driver.sh 1203620 user:gungnir` wrote to
`/etc/armada/game-tweaks.json` (backup: `game-tweaks.json.bak-turnip-ai`):

```json
"1203620": { "enabled": true, "turnipDriver": "user:gungnir" }
```

Other games (and `global`) were preserved. (The operator had already set
`user:armada-turnip` for 1614550/2075800/2570210 and `global.turnipDriver=stable`.)

## 3. Verified through the real launch path ✅

`armada-game-launch` is what Steam runs before the game. Running it for the appid
(`SteamAppId=1203620 /usr/libexec/armada/armada-game-launch /usr/bin/env`) now
exports:

```
VK_DRIVER_FILES=/var/home/armada/.cache/armada-turnip/gungnir.json:/usr/share/vulkan/icd.d/freedreno_icd.x86_64.json:/usr/share/vulkan/icd.d/freedreno_icd.i686.json
VK_ICD_FILENAMES=<same>
```

`~/.cache/armada-turnip/gungnir.json` is the manifest `armada-game-launch` writes
for a user driver; loading it reports **`Turnip Adreno (TM) 830`, Mesa
27.0.0-devel** (Gungnir). So the pick is live.

## 4. Fallback is safe ✅

Pointing the appid at a non-existent driver (`user:does-not-exist`) makes
`armada-game-launch` log `no Turnip driver 'user:does-not-exist', using the
default` and export **no** `VK_DRIVER_FILES` — the game falls back to the system
driver rather than failing. Restored to `user:gungnir` afterwards.

## Enshrouded benchmark prep (for Phase 4)

- **Scene/operator:** the human operator needs **up to ~1 min** from launch to set
  up a complex scene ⇒ **discard the first ≥60 s** of samples
  (`--ignore-start 60`, i.e. 60 s warm-up) before the timed window.
- **Path:** Proton → winevulkan → Turnip (Vulkan), so Gungnir's autotuner / OQ /
  GMEM changes apply directly. FPS via gamescope (launch from Game Mode) or
  MangoHud.
- **Driver A/B:** `stable` (26.3.1) vs `user:armada-turnip` (vanilla 27) vs
  `user:gungnir` (27 + Gungnir), same scene, same duration, alternated.

## Notes / gotchas

- The **host has `file`/`grep`/`ldd`/`python3` but no `objdump`/`readelf`**; the
  install/per-game scripts were changed to match the glibc NEEDED string with
  `grep -a` instead of `objdump -p`.
- `/etc/armada/game-tweaks.json` is root-owned; the privileged path is
  `armada-control.service` over `/run/armada/control.sock` (root-only). With
  passwordless `sudo` enabled, `per-game-driver.sh` writes it directly; otherwise
  it prints the UI steps + the exact `sudo` command.
- A running Steam must relaunch the game for `armada-game-launch` to re-read the
  config.
