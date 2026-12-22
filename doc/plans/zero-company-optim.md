# Star Wars: Zero Company (AppID `2075800`) on odin3 — Option B (native only, Vela for frame gen)

**Date:** 2026-12-22  
**Target device:** AYN Odin 3 (Snapdragon 8 Elite / Adreno 830, 1920x1080 6" 120 Hz, Armada OS, Linux 7.2.x)  
**Game:** STAR WARS Zero Company (UE 5.6.1), AppID `2075800`, build `26445778`, install dir `~/.local/share/Steam/steamapps/common/Star Wars Zero Company`  
**Current device tweaks:** `steamCompatTool: armada-proton`, `fexProfile: compatible`, `turnipDriver: user:armada-turnip`, Steam launch option `/usr/libexec/armada/armada-game-launch %command%`  
**Source mod:** `zero-company/` git submodule = `github.com/geeksville/zero-company-steam-deck` (fork of `leviritchie/zero-company-steam-deck`), upstream base `f4f5201` (v1.8). Local work lives on submodule branch `odin3`.

---

## Goal & Constraints

- Get **Option B** of the upstream mod running **fast** on odin3: native 1080p/upscaled rendering with the Lumen/GI kill-switches, UE4SS + `SWZC_DeckOptimizer` Lua runtime optimizer.
- **No lsfg-vk / Lossless Scaling frame gen.** odin3 uses **Vela via the Decky plugin** for frame gen (and any FSR4 upscaling); therefore only `install.sh --no-framegen` (Option B) is deployed and the `~/.config/lsfg-vk` profile is never configured.
- **All changes stay in the local submodule** (`zero-company/`): odin3/Armada deploy scripts and the adaptations needed because we are not a Steam Deck. Later: send a PR upstream.
- **Patch provenance requirement:** the heavy upstream payload must be *patches that apply on top of the game*, not copies of game/publisher content. Audit and convert Layer 1 (currently a repacked config pak with full copies of the game's `Default*.ini`) — see Task 1.
- **Current stage:** initial test is *"does the game launch with the changes?"*. Busy-scene performance scripting will be defined by the user in a later phase; do not invent gameplay automation.

---

## What the Upstream Mod Does (as of v1.8)

Entry points: `install.sh` (default = Option A with lsfg-vk; `--no-framegen` = Option B), `install_no_framegen.sh` (wrapper), `uninstall.sh`, Windows powershell variants.

- **Layer 1 — `Layer1_Pak_And_Config/`**
  - Game dir: `SWZeroCompany/Content/Paks/~mods/ZZZ_SteamDeck60_P.pak` (186,920 B, UE 5.6.1 Pak V11). Mount point `../../../`, contains **4 files**: `SWZeroCompany/Config/DefaultDeviceProfiles.ini` (35,234 B), `DefaultEngine.ini` (64,478 B), `DefaultScalability.ini` (3,742 B), `DefaultVTPools.ini` (82,630 B).
  - Proton prefix: `compatdata/2075800/pfx/drive_c/users/steamuser/AppData/Local/SWZeroCompany/Saved/Config/Windows/{Engine,DeviceProfiles,Scalability}.ini` (copied over; originals backed up once as `*.orig.bak`) and in-place patching of `GameUserSettings.ini` (quality groups 0, Nanite off, 100% screen percentage, TAAU, frame gen off, vsync off, HDR off, etc.; template also sets 1280x800 but existing user files are patched in place so their resolution is kept).
- **Layer 2 — `Layer2_Runtime_Optimizer/`**
  - `SWZeroCompany/Binaries/Win64/dwmapi.dll` (UE4SS proxy loader, 279,552 B) + `ue4ss/UE4SS.dll` (19,763,712 B), `UE4SS-settings.ini` (all hot-path hooks off except `HookEngineTick=1`), `UE4SS_Signatures/*.lua`, `Mods/shared/UEHelpers/UEHelpers.lua`, `Mods/SWZC_DeckOptimizer/Scripts/main.lua` (v1.8, 12,504 B), `Mods/mods.txt` (only `SWZC_DeckOptimizer : 1`).
  - These binaries are **not in git** (`.gitignore`: `*.dll`); `install.sh` downloads `SWZeroCompany_SteamDeck60.zip` (8,511,824 B) from the upstream GitHub release when `UE4SS.dll` is missing from the payload dir. **UE4SS is MIT** (LICENSE included).
  - Runtime Lua: on map transitions applies CVar kill-switches (Lumen/VSM/Nanite/DFAO/VolumetricFog/SSR/Hair/Cloth…), one-shot SkyLight recapture, light/shadow trimming, tick throttling; O(1) world-change watcher every 2 s; **zero per-frame sweeps**.
- **Launch option (Option B):** `WINEDLLOVERRIDES="dwmapi=n,b" %command%` — forces the game's own `dwmapi.dll` (UE4SS proxy) to be used. Option A additionally sets `ENABLE_GAMESCOPE_WSI=0 DXVK_HDR=0` for lsfg-vk.
- **Steam Deck assumptions that do not hold on odin3:** lsfg-vk install (`uname -m` x86_64 gate; irrelevant with `--no-framegen`), SD-card library globs (`/run/media/mmcblk0p1`, `/run/media/deck/*`), QAM 30/40/90 FPS + 90 Hz instructions, gamescope WSI/HDR env, and the Steam launch-option prefix itself (Armada wraps the game with `/usr/libexec/armada/armada-game-launch %command%`, which applies per-game settings from `/etc/armada/game-tweaks.json`).

---

## odin3 / Armada Facts

- Game is installed in the internal library; Proton prefix exists (`compatdata/2075800/version` = `11.0-100`). `Saved/Config/Windows/GameUserSettings.ini` exists (user has played 118 min; current values: `UpscaleType=FSR`, `ResolutionPercentage=33.333336`, `TargetFrameRate=30`, `ResolutionSizeX/Y=1920x1080`, borderless `FullscreenMode=1`).
- `~mods` and `Binaries/Win64/ue4ss/` are **not yet present** (no previous mod install); `~/.config/lsfg-vk` does **not** exist.
- `/etc/armada/game-tweaks.json` has entry `"2075800": {enabled: true, fexProfile: "compatible", name: "STAR WARS Zero Company\u2122", steamCompatTool: "armada-proton", steamResolution: "Default", turnipDriver: "user:armada-turnip"}` (2-space indent, sorted keys, ASCII-escaped, trailing newline).
- `armada-game-launch` (`system_files/usr/libexec/armada/armada-game-launch` in `armada/`) merges `/usr/share/armada/game-tweaks.json` + `/etc/armada/game-tweaks.json` (`armada_game_tweaks.py`) and applies the per-game **`env`** dict verbatim last in `apply_perf()`. This is the clean odin3 equivalent of Steam launch-option env: add `"env": {"WINEDLLOVERRIDES": "dwmapi=n,b"}` to the 2075800 entry.
- `sudo` on odin3 is passwordless (`sudo -n true` OK). Device has `python3` 3.14, `unzip`, `rsync`. Steam is running in Game Mode (gamescope `--custom-refresh-rates 60,120`).
- Game paks: `pakchunk0-Windows.pak` = 4.4 GB (game's own `SWZeroCompany/Config/Default*.ini` live inside it; no loose `Config` dir in the install).

---

## Subtasks

### Task 0 — Submodule + plan (done 2026-12-22)
- [x] `git submodule add https://github.com/geeksville/zero-company-steam-deck.git zero-company`; `.gitmodules` + gitlink.
- [x] Plan doc (this file).
- [x] Investigate upstream scripts/payloads and odin3/Armada launch mechanics (recorded above).

### Task 1 — Audit payload / patch provenance; make Layer 1 patch-on-top-of-the-game
**Goal:** no publisher/game content redistributed in the repo; changes are patches/edits applied at install time to the game's own files.
- [ ] Extract the game's **original** `SWZeroCompany/Config/Default{Engine,DeviceProfiles,Scalability,VTPools}.ini` from `pakchunk0-Windows.pak` (cross-build `repak` for aarch64 or a small Python pak reader; keep tooling in `tools/` or the submodule, binaries out of git) and diff them against `/tmp`-extracted copies of `ZZZ_SteamDeck60_P.pak`.
- [ ] Confirm what the mod actually changes in each file, and **why a pak is needed at all** (vs. only `Saved/Config/Windows/*.ini` overrides). Test: install without the pak, compare `console variables`/behaviour (e.g. `r.ScreenPercentage`, device profile selection — note `[Windows DeviceProfile]` is populated as well as `[Windows_SteamDeck DeviceProfile]`).
- [ ] Establish provenance of `SavedConfig` `DeviceProfiles.ini` / `Scalability.ini` / `Engine.ini` (are they derived from the game's originals or synthetic?). The pak holds **full copies**: `DefaultEngine.ini` (704 lines, `CoreRedirects`, maps, BitReactor classes), `DefaultVTPools.ini` (82 KB of per-map pool tables e.g. `HM_Cly_010_Root`) — this is the "copyrighted content" concern.
- [ ] Design the patch format: e.g. per-file transformation scripts/diffs that take the extracted original as input and emit the modified config at install time (UE pak writer/repacker, or drop the pak if `Saved/Config` suffices). Patch files must contain only our changes (key/value edits, diff hunks), not whole copies of the game's inis.
- [ ] Verify the patch-on-top install produces identical runtime config behaviour (USE log / console vars / visual check), and document the procedure in the submodule README.

### Task 2 — odin3 / Armada support in the submodule (done 2026-12-22, initial version)
- [x] `zero-company/odin3/armada_tweaks.py`: stdlib JSON editor for `/etc/armada/game-tweaks.json` (`set-env` adds/replaces `dwmapi=n,b` in `WINEDLLOVERRIDES` for 2075800; `clear-env` removes only our token; once-only backup `.zero-company.bak`; `--file` for offline tests).
- [x] `zero-company/odin3/install_odin3.sh` (device-side): reuses upstream `install.sh --no-framegen` for Layer 1/2, then sets the Armada env override, warns if the Steam launch option does not contain `armada-game-launch`, prints odin3 launch notes (no lsfg-vk; Vela/Decky does frame gen).
- [x] `zero-company/odin3/uninstall_odin3.sh`: upstream `uninstall.sh` + `armada_tweaks.py clear-env`.
- [x] `zero-company/odin3/deploy.sh` (workstation): fetch/cache upstream release zip (UE4SS binaries) into `.cache/`, merge release + checkout into a staging bundle (checkout wins), rsync to `armada@odin3:~/zero-company-deploy/bundle`, run install/uninstall over ssh. `--uninstall`, `--host`, `--game-dir`, `--dry-run`.
- [x] `zero-company/odin3/README.md` documenting differences from Steam Deck.

### Task 3 — Initial launch validation on odin3
- [x] `zero-company/odin3/deploy.sh` from the devcontainer; verified on device: pak + inis + `.orig.bak`, `dwmapi.dll`, `ue4ss/UE4SS.dll`, `Mods/SWZC_DeckOptimizer/Scripts/main.lua`, `/etc/armada/game-tweaks.json` `env.WINEDLLOVERRIDES="dwmapi=n,b"` (backup `.zero-company.bak`).
- [x] Launched via `tools/perf_capture.py start --app "Zero Company"` (session `20261222-204016-star-wars-zero-company`): game stays alive and renders (`flips/s=30.8`, `fps=22.4`, `game_gpu=896.9 ms/s`, CPU ~3.6 cores, GPU 1100 MHz); no CrashReportClient files.
  - `ue4ss/UE4SS.log`: `PS scan successful` (found GMalloc/FName::ToString/GNatives/GameEngineTick; `FUObjectHashTables::Get` and `ConsoleManagerSingleton` not found — non-fatal), Lua signature scans ~11–13 s each under FEX, `[SWZC_DeckOptimizer] v1.8 loaded`, then `MapLoadPass1/2/3 [MISSION]: lightDist=26 shTrim=11 skel=49 edOff=3 comp=36 act=5`.
  - process env: `WINEDLLOVERRIDES=dwmapi=n,b;steam.exe=b;...;dxgi=n;...` (Armada applied our override).
- [x] Findings: UE4SS + Lua under FEX works but startup is slow (~80 s from UE4SS start to mod load: 5.4 s AOB scan + four ~11–13 s Lua signature scans + hook setup; first `MapLoadPass1` at ~2.5 min after launch). Vela/OptiScaler still loads: `vela-launch` sets `WINEDLLOVERRIDES=dxgi=n;dxgi=n,b`, but `armada-game-launch` replaces it with our `dwmapi=n,b`; the kit overlay + Proton's `dxgi=n` still load `OptiScaler.log` (`hkD3D12CreateDevice Adapter Desc: Turnip Adreno (TM) 830`, FSR4 preset hook, XeSS/NGX init) and the Vela NPU layer creates devices. Task 4 should decide whether to merge Vela's `dxgi=n,b` token into our value and whether the mod's TAAU 100% disables Vela upscaling.
- [ ] Uninstall/re-install round-trip check (restore `GameUserSettings.ini` from `.orig.bak`, env removed, no leftover ue4ss dir).

### Task 4 — Performance on odin3 + Vela integration
- [x] Busy-scene baseline capture (user-positioned scene, `tools/perf_capture.py`, session `20261222-205905-star-wars-zero-company`, snapshot `20261222-205941-busy`, 30 s): **22.4 FPS**, DRM flips 22.4/s, game GPU 757.5 ms/s (75.8%), game CPU 4.68 cores (of 8), GPU 1100 MHz (94% residency), GPU 84.6 °C / CPU 86.7 °C, display 120 Hz. Raw artifacts: `artifacts/perf-capture/20261222-205905-star-wars-zero-company/`.
- [ ] Confirm Vela frame gen works via the Decky plugin with Option B (no lsfg-vk) and record FPS/latency.

**Task 4 observations (2026-12-22, recorded for the 1080p/Vela/tuning work the user is handling separately):**
- Power profile was **Balanced** (`/var/lib/armada/powerd.state`), which applies `[underclock.SM8750.medium]` → `cpu_max_policy0=2227200`, `cpu_max_policy6=2246400` (matches `scaling_max_freq`, governor `conservative`); thermal cooling state 0 (not kernel throttling). Quick A/B in the same scene (session `20261222-210433-...`, Performance for 14 samples then Balanced for 118): Performance 24.55 FPS / GPU 865.7 ms/s / CPU 5.01 cores / CPU 93.1 °C vs Balanced 23.78 FPS / GPU 793.8 ms/s / CPU 4.94 cores / CPU 85.4 °C; profile restored to Balanced.
- Vela/OptiScaler created an FSR4 context `640x360 -> 1920x1080` (SGSR3 Vela live model `fsr4fast`, FSR 4.1.1 VK INT8, HDR, network every 1 frame) during boot/menu; `npu/layer-2075800.log` logged 1200 NPU jobs (HTP 1.8–2.2 ms/job) and **both the NPU and OptiScaler logs stop at 12:52:35/12:52:42 local, before the mod's `MapLoadPass1` at 12:53:37** → FSR/Vela upscaling is inactive in the busy scene. The mod Lua applies `r.FidelityFX.FSR.Enabled 0`, `r.ScreenPercentage 100`, `r.AntiAliasingMethod 2`, `r.TemporalAA.Upsampling 0` at map load; the game's own `SWZeroCompany.user_settings` still says `UpscaleType=FSR`, `ResolutionPercentage=33.33`, `UpscaleQuality=UltraPerformance`, `TargetFrameRate=45`, `VSyncRate=Off`. `GameUserSettings.ini` is rewritten by the game from its own settings (the upstream GUS patch alone does not stick for UpscaleType/ResolutionPercentage).
- Per-thread in the busy scene: GameThread 0.78 core, Foreground Work ×2 ~0.56, Background Work ×5 ~0.40 (nice 3), RenderThread 0.27, RHIThread 0.13; workers mostly in `ntsync_schedule` when sampled.
- Steam/QAM state: `GAMESCOPE_FPS_LIMIT=60`, `GAMESCOPE_LIMITER_FEEDBACK=1`, display 120 Hz (vblank ~118–120), HDR on (`GAMESCOPE_DISPLAY_HDR_ENABLED=1`, `DXVK_HDR=1`), three DPU planes (game 1920×1080 + MangoHud 1920×64 + blank overlay 1920×1080; DPU 269 MHz / bw 6.56 GB/s).
- **Root-cause fix applied in `zero-company/` (`SWZC_DeckOptimizer/Scripts/main.lua`, O(1) world watcher):** upstream's 2 s `LoopAsync(2000)` watcher called `UEHelpers.GetWorld()` → `UEHelpers.GetPlayerController()` → `FindAllOf("PlayerController")`, triggering a full `GUObjectArray` linear scan on `GameThread` every 2.00 s (**~150–175 ms freeze**, GPU dropping to ~1 ms). Replaced `get_world()` with `UEHelpers.GetGameViewportClient().World` (cached `Engine`, true O(1) pointer read) + `GameInstance:GetWorld()` fallback. Validated on `odin3` (session `20261222-212141-star-wars-zero-company`, snapshot `20261222-212737-busy-o1-watcher`): `UE4SS.log` confirms `world watcher using O(1) Engine.GameViewport.World` + `MapLoadPass1/2/3`, **0 spikes >120 ms** (was 5 × 140–175 ms per 10 s), and mean busy-scene FPS rose **22.4 → 24.9 FPS** (+11.2%; DRM flips 22.4 → 25.5/s).
- **FSR / Vela upscaling re-enabled in `zero-company/` (`1c00b6c`):** removed the mod's forced `r.FidelityFX.FSR.Enabled=0`, `r.NGX.Enable=0`, `r.Streamline.InitializePlugin=0`, `r.XeSS.Enabled=0`, `r.AntiAliasingMethod=2`, `r.TemporalAA.Upsampling=0`, `r.ScreenPercentage=100`, and `install.sh`'s `UpscaleType=TAAU` overwrite across `main.lua`, `Engine.ini`, `DeviceProfiles.ini`, `Scalability.ini`, `install.sh`, and `ZZZ_SteamDeck60_P.pak` (repacked V11 with `repak`). Verified live on `odin3` (session `20261222-214956-star-wars-zero-company`, snapshot `20261222-215332-busy-fsr-up`): Vela NPU (`fsr4npud_nf4_k1h_360`, 640×360 → 1920×1080) now runs continuously in the busy scene (**6,000+ jobs, HTP 2.3–2.4 ms, 0 errors/fallbacks**), and GPU busy dropped **~80–89% → 56–66%** (~24 ms/f).
- **Why Performance mode + FSR UltraPerformance still sits around ~24–27 FPS (two new CPU findings):**
  1. **Thermal throttling on the Prime cores (`cpu6/7`) under Performance mode:** `cpu-0-5-1` / `cpu-1-1-1` hit **92–93 °C** (thermal trip 90 °C, fan 255/255), driving `cooling_device2 (cpufreq-cpu6)` to state **9/15**, which throttles the Prime cores back down to **2.44 GHz** — almost no faster than Balanced's 2.25 GHz!
  2. **UE5 thread contention on the Prime cores (fixed via `odin3/thread_tuner.py` + `swzc-thread-tuner.service`, submodule commit `80d5294`):** `Background Work` (8 threads, `nice 3`, burning 2.1–2.5 cores total — active UE5 ParallelFor/frame-helper work, NOT spin loops: starving them onto 1–2 cores drops FPS to 20.7) + `PSOPrecompilePo` (6 threads) + `BackgroundThrea` (2 threads) share all 8 cores (`0-7`) with `GameThread`, causing `GameThread` to suffer **50–194 ms/s of runqueue wait** (`CPU PSI some = 29%`) and heating Prime cluster `cpu6/7`. Unprivileged ABBA on live `PID 55303` (pinning `Background Work`/`PSOPrecompilePo`/`BackgroundThrea` to non-Prime `cpu0-5` at `nice 15`, leaving `GameThread`/`RenderThread 0`/`RHIThread`/`Foreground Work` untouched on `0-7` at `nice 0`): **A1 `28.57` → B1/B2 `30.77 / 32.98` (+11.5% mean, Prime `c6` rose `2649 → 2841 MHz`, cooling `8 → 7`) → A2 `28.59 FPS`**. Implemented as an unprivileged systemd user service (`swzc-thread-tuner.service`, auto-detects Prime vs non-Prime via sysfs `cpu_capacity`, no-op on homogeneous CPUs like Steam Deck, wired into `install_odin3.sh` / `uninstall_odin3.sh`) and verified automatically tuning 14 background threads on a fresh game launch (`PID 69017`).
- **Bit Reactor background-system CVars added to `main.lua`, `DeviceProfiles.ini`, `Engine.ini` and `ZZZ_SteamDeck60_P.pak`:** `br.BackgroundRayCaster.NumThreads=2`, `br.BackgroundRayCaster.MSSleepPerChunk=1`, `br.Camera.SuspendIdleCoordinators=1`, `br.camera.enableslowtick=1`, `br.Camera.BackgroundRefreshHz=15`, `br.ObjectHiding.EventDrivenClean=1`, `br.npc.Optimizations=1`, `br.portraits.renderDelta=0.5` (was 0.1). (`br.audio.ToggleEarlyReflections` / `ToggleWwiseSpatialAudio` were skipped — they are console toggle commands, not settable value CVars.) Retest on `odin3` (Performance profile, tuner active, fresh launch + 8× A via harness; session `20261222-222548-star-wars-zero-company`, snapshot `20261222-222939-busy-br-cvars2`): **28.3 FPS / flips 28.1/s / GPU 609.1 ms/s (60.9%) / game CPU 5.06 cores** vs pre-tuner/pre-br `busy-fsr-up` **24.4 FPS / GPU 662.8 ms/s / CPU 4.99 cores**. Per-frame thread CPU vs pre-tuner+pre-br: `Background Work` 87.0 → **72.2 ms/f** (−17%), `AK::EventManage` 6.9 → **5.7 ms/f** (−17%), `RenderThread` 11.1 → **9.9 ms/f** (−11%), `GameThread` 31.3 → **28.6 ms/f** (−9%), GPU 27.2 → **21.5 ms/f** (−21%). Caveat: fresh launch + A presses may not be pixel-identical to the user-positioned busy scene; CPU still throttles around 94 °C (cooling 4/8; `c6` 2649 MHz) under Performance mode. Also observed: the game deletes `Saved/Config/Windows/Engine.ini` after launch, so `SavedConfig/Engine.ini` only applies at startup — keep startup CVars in the pak's `Default*.ini`/`DeviceProfiles.ini` and runtime CVars in `main.lua`.

### Task 5 — Upstream PR (after 1–4)
- [ ] Generalize installer for non-Steam-Deck Linux handhelds (Armada paths/launch env/1080p notes), land Task 1 patch-based payload, docs.
- [ ] Push submodule branch to `geeksville/zero-company-steam-deck`, open PR against `leviritchie/zero-company-steam-deck`; writeup `doc/reports/pr-zero-company.md`.

---

## Risks / Open Questions

| Risk | Notes / mitigation |
| --- | --- |
| UE4SS under FEX/Proton | `dwmapi.dll` + `UE4SS.dll` are x86_64 Windows code running through FEX in the armada-proton prefix; Lua + AOB scanning may be slow or fail. Verify in Task 3; fallback is Layer 1 alone. |
| Publisher content in Layer 1 | Pak currently carries full `Default*.ini` copies (incl. 82 KB per-map `DefaultVTPools.ini`); Task 1 converts to patch-on-top. Don't push upstream before this is resolved. |
| 1080p vs Deck 800p | Upstream tuned for 1280x800/90 Hz; Odin 3 is 1080p/120 Hz. Native 1080p is 1.82x pixels; likely needs Vela upscaling and/or lower `r.ScreenPercentage` (Task 4). |
| Vela hook vs mod settings | Mod forces TAAU 100% and disables FSR/NGX/FrameGen; may conflict with Vela/OptiScaler upscaling. Decide in Task 4 with the user. |
| `/etc/armada/game-tweaks.json` edits | Root-owned; edited via sudo with backup; `armada_tweaks.py` is idempotent and `--file`-testable. |
| Steam config reset | Installing into game dir adds files only (`~mods` pak, `dwmapi.dll`, `ue4ss/`); Steam "verify integrity" may re-download originals but doesn't conflict with added files. Uninstall restores `.orig.bak` inis. |
| Armada-proton updates | `compatdata/2075800` prefix stays; `WINEDLLOVERRIDES` via `/etc/armada/game-tweaks.json` survives tool updates (user override file). |

## Validation Checklist (end of each phase)
- [ ] `tools/check-no-pii.sh` passes in `nativizer`.
- [ ] Submodule branch clean & committed; superproject gitlink updated.
- [ ] odin3 state documented (what is installed, backups present) and `odin3/uninstall_odin3.sh` verified.
