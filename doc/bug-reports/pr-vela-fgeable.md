# PR draft: Vela — attach NPUFG standby only for games with FrameGen enabled

- **Fork:** https://github.com/geeksville/vela
- **Branch:** `pr-vela-fgeable` at `3cdea74`, based on upstream `zrprod9-cmyk/vela:main` `e724952` (`Vela 0.32.1`)
- **Open PR:** https://github.com/zrprod9-cmyk/vela/compare/main...geeksville:pr-vela-fgeable?expand=1
- **Files changed:** `plugin/py_modules/npu_extra.py`, `plugin/py_modules/vela_launch.py`, `plugin/tests/test_npu_extra.py` (+49 / −7)

---

## PR body

### Summary

Turning Frame Generation off for the last FG-enabled game left the NPUFG layer manifest installed, and `vela-launch` injected `VK_LAYER_VELA_npufg` in 0 ms standby mode into every active Vela game whenever that manifest existed — even with `fg=0` and no `npu_extra` state. For Enshrouded this caused a hard crash at Vulkan swapchain creation on every subsequent launch.

Two small fixes:

1. `npu_extra.sync_manifests()` now keeps `VkLayer_VELA_npu_30_fg.json` only while at least one game's `npu_extra` state has `fg` enabled (instead of whenever `fg_ready()` is true).
2. `vela_launch.inject_npufg_standby()` now attaches the FG layer only when the launched game's own `npu_extra/<appid>.json` has `fg: true`; a manifest left by another game or an older state no longer puts NPUFG into a FrameGen-off game.

### Root cause

1. `npu_extra.sync_manifests()` computed:

   ```python
   want_fg = self.fg_layer_found() and (self.fg_ready() or any(bool(st.get("fg")) for st in games.values()))
   ```

   On a capable device `fg_ready()` is true even when no game has FG enabled, so the FG implicit-layer manifest stayed in `~/.local/share/vulkan/implicit_layer.d/` after FrameGen was turned off.

2. `vela_launch.inject_npufg_standby()` then did:

   ```python
   if not base or not any(os.path.isfile(os.path.join(base, m)) for m in NPUFG_MANIFESTS):
       return env
   ...
   out.setdefault("VELA_NPUFG", "1")
   out.setdefault("VELA_NPUFG_LIVE_FILE", os.path.join(live_dir, f"npufg-{aid}.ini"))
   ```

   It treated the presence of the manifest as "attach the layer to this game", regardless of whether this game had FG on. Because FG had been enabled once and then turned off, `/tmp/vela-live/npufg-1203620.ini` contained only `fg=0`, but the layer was still loaded in standby.

### Observed failure on Odin 3

- 18:16:53: FrameGen was enabled for Enshrouded → `VkLayer_VELA_npu_30_fg.json` created.
- 18:24:26: FrameGen was turned off → `npu_extra/1203620.json` removed and launch tokens removed, but the manifest remained.
- Every later launch loaded `VK_LAYER_VELA_npufg` in standby and Enshrouded died around 3 s in:

  ```text
  [graphics] swapchain backbuffer format is 'R8G8B8A8_unorm (37):Rec709 sRGB (0)'
  ```

  followed by a crash dump (`crash_dumps/enshrouded_20261221_022503`, `..._022858`); `Initialize 'SwapChain'` never completed. With the kit off (`launch.json` `on:false`, so `vela-launch` does not run `inject_npufg_standby`) the game passed `Vulkan swap chain created` / `Initialize 'SwapChain' done` normally. Removing the stale manifest (and live ini) fixed the next normal Vela launch; the game reached the main menu with the Vela kit/NPU layer active.

### Solution

- **`plugin/py_modules/npu_extra.py`**: `want_fg` now requires `any(bool(st.get("fg")) for st in games.values())`; the FG manifest is removed when the last FG-enabled game is disabled and recreated when FG is enabled again.
- **`plugin/py_modules/vela_launch.py`**: added `npufg_enabled(appid, kits=None)` reading `<settings>/npu_extra/<appid>.json`; `inject_npufg_standby()` returns unchanged env unless that state has `fg` true. This keeps FG-on games on the live-toggle standby path while preventing cross-game/user-old-state leakage into FG-off games.
- **`plugin/tests/test_npu_extra.py`**:
  - `sync_manifests()` with no FG state installs the SR manifest but not the FG manifest; enabling FG on a test game installs it; disabling the last FG game removes it.
  - `inject_npufg_standby()` does not inject without state, with `fg: false`, with anti-cheat, or with `DISABLE_VELA_NPUFG=1`; it injects when the game's state has `fg: true` and a manifest exists.

### Validation

```text
python3 -I tests/test_npu_extra.py        -> test_npu_extra OK
python3 -I tests/test_npu.py              -> ok
python3 -I tests/test_crashrep.py         -> 85 checks, 0 failed
python3 -I tests/test_nofg.py             -> 30 checks, 0 failed
python3 -I tests/test_v08_uninstall.py    -> test_v08_uninstall OK
python3 -I tests/test_kit_files.py        -> 14 checks, 0 failed
python3 -I tests/test_kits_sync_paths.py  -> PASS
python3 -I tests/test_launcher_learn.py   -> OK
python3 -I tests/test_nonsteam_launchers.py -> OK
```

On `odin3`, removing the stale `VkLayer_VELA_npu_30_fg.json` and `/tmp/vela-live/npufg-1203620.ini` let Enshrouded launch through the normal Vela kit and reach `PlaySelection`; the fix above makes that cleanup automatic and prevents FG-off games from receiving the standby layer.

### Notes

- Games that start with FG enabled keep the existing live-toggle behavior (the layer is attached in standby with `fg=1`).
- A game started with FG **off** no longer gets the NPUFG layer in standby; enabling FG mid-game may require a game restart until Vela offers a safe per-game standby opt-in.
- Enshrouded with FG actually enabled still crashes with `VK_LAYER_VELA_npufg` at swapchain creation; this PR only fixes the leakage into FG-off launches. Keep FrameGen off for Enshrouded until that layer/game interaction is fixed.
