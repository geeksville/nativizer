# PR draft: Vela — fix native-Vulkan API detection and add Enshrouded DLSS profile

- **Fork:** https://github.com/geeksville/vela
- **Branch:** `pr-enshrouded` at `093b017`, based on upstream `zrprod9-cmyk/vela:main` `e724952` (`Vela 0.32.1`)
- **Open PR:** https://github.com/zrprod9-cmyk/vela/compare/main...geeksville:pr-enshrouded?expand=1
- **Files changed:** `plugin/py_modules/profiles.py`, `plugin/py_modules/sgsr3.py`, `plugin/tests/test_vulkan.py` (+63 / −4)

---

## PR body

### Summary

Enshrouded (`1203620`) is a native-Vulkan game on Adreno 830/Turnip. Two issues prevented Vela's **FSR 4 Fast** from starting and hid the DLSS option from the game menu:

1. **`observed_api()` misclassified Enshrouded as DX12.** Vela's mixed-API (DX12 + Vulkan) heuristic relies on `observed_api(OptiScaler.log)` to switch a game to the Vulkan route after it has run. OptiScaler's own GPU-identification probe creates a D3D12 device through vkd3d-proton in **every** game and logs `hkD3D12CreateDevice Adapter Desc: ...` before its `Detected GPUs:` summary. `observed_api()` treated that probe as the game using DX12, so Vela kept Enshrouded on the D3D route, left `"vk": false` in the NPU state, and never added `VELA_VK_SPOOF_GPU=nvidia` / `VELA_VK_FSR4=1`.
2. **Enshrouded initializes NGX before `dxgi.dll` is loaded and loads `nvngx_dlss.dll` directly.** After the Vulkan API detection was fixed, the Vela NPU layer spoofed the GPU to `NVIDIA GeForce RTX 4090` and Enshrouded passed `DLSS GetFeatureRequirements`, but it then failed NGX initialization:

   ```text
   [E] [graphics] NVIDIA NGX not available on this hardware/platform, info: NVSDK_NGX_Result_FAIL_FeatureNotSupported
   ```

   Enshrouded statically imports `dbghelp.dll` and loads `dxgi.dll` late (during `GraphicsSystem`/swapchain setup). Switching the Vela kit proxy to `dbghelp.dll` makes OptiScaler load at process start. Two further pieces were needed: Armada's Proton removes `nvapi64.dll` when no NVIDIA kernel module is present (`No NV driver found, disabling nvapi`), causing OptiScaler's `possibleNvidia` probe to fail and set `DLSSEnabled = false`; and OptiScaler does not intercept a direct `nvngx_dlss.dll` load unless `NvngxDlssPath` is configured. Adding `PROTON_FORCE_NVAPI=1` and pointing `Libraries/NvngxDlssPath` at the proxy DLL (`dbghelp.dll`) makes OptiScaler handle the game's NGX Vulkan calls and the game exposes DLSS in its settings menu.

### Problem

On Odin 3 (AYN Odin 3, Adreno 830/Turnip, Armada OS, Vela 0.32.1, OptiScaler `v10.0.0-dev b995e68e`):

- Enshrouded's graphics menu showed only FSR 3 / FXAA / None; no DLSS.
- Vela showed *"The game never asked for upscaling with the input Vela uses."* (`st.neverAsked`), because Vela's FSR 4 / FSR 4 Fast Vulkan path rides on the game's DLSS NGX Vulkan input, and Enshrouded was using its built-in FSR 3 path.
- `npu/1203620.json` had `"vk": false`; the game process lacked `VELA_VK_SPOOF_GPU=nvidia` and `VELA_VK_FSR4=1`.
- `OptiScaler.log` contained:

  ```text
  [I]  Upscalers.VulkanUpscaler: sgsr3
  [I] hkD3D12CreateDevice Adapter Desc: Turnip Adreno (TM) 830
  [I]  Detected GPUs:
                        Turnip Adreno (TM) 830
                            dxgi is dxvk: true, d3d12 is vkd3d-proton: true
  ```

  The `hkD3D12CreateDevice` line came from OptiScaler's own `IdentifyGpu` probe, not the game. `sgsr3.observed_api(OptiScaler.log)` returned `"dx12"`; `gamecheck.verdict(..., observed="dx12")` therefore omitted `"vulkan": True`.
- Enshrouded's own game log confirmed native Vulkan (`Vulkan instance version 1.4.0`, `Vulkan device 0 (Turnip Adreno (TM) 830)`) and `[graphics] Skipping DLSS on non-Nvidia GPU`.

With only the Vulkan tokens applied (observed_api fix + `VELA_VK_SPOOF_GPU=nvidia` / `VELA_VK_FSR4=1`), the game saw `NVIDIA GeForce RTX 4090` (vendor `0x000010de`) and logged `DLSS GetFeatureRequirements succeeded` / `DLSS GetFeatureDeviceExtensionRequirements succeeded`, but still failed with `NVSDK_NGX_Result_FAIL_FeatureNotSupported` and kept DLSS out of the menu. `OptiScaler.log` showed it was loaded as `dxgi.dll`, had no `NVSDK_NGX_*` calls, and reported `dlss: false`.

With the `dbghelp.dll` proxy but without `PROTON_FORCE_NVAPI=1` / `NvngxDlssPath`, OptiScaler loaded early (`OptiScaler working as dbghelp.dll, system dll loaded`) but still logged `Upscaler support - ... dlss: false` and `CheckUpscalerFiles nvngx.dll not found!`; Enshrouded still failed NGX initialization.

### Solution

**Commit `093b017` — `plugin: fix Vulkan API detection and add Enshrouded DLSS profile`**

1. **`plugin/py_modules/sgsr3.py`**
   - **`observed_api()`**: split OptiScaler's log at the `Detected GPUs:` summary and search `_RX_DX12_LOG` only in the part **after** it. The `hkD3D12CreateDevice` line emitted by OptiScaler's own `IdentifyGpu::updateD3d12Capabilities()` probe (before `Detected GPUs:`) no longer counts as the game using DX12. DX11 evidence is checked before the Vulkan fallback (`Upscalers.VulkanUpscaler` config line), preserving DX11 detection while native Vulkan games with both DX12 and Vulkan markers resolve to `"vulkan"`.
   - **`proxy_dll()`**: fall back to a profile's `proxy_dll` (`self.get_override(...) or profiles.proxy_dll(appid) or DEFAULT_PROXY_DLL`). Precedence is: existing kit state → user per-game override (`sgsr3-overrides.json` / Vela's Proxy DLL selector) → game profile → `dxgi.dll`.

2. **`plugin/py_modules/profiles.py`**
   - Add the Enshrouded profile (`1203620`, also mapped from `enshrouded.exe` in `EXES`):

     ```python
     "1203620": {"name": "Enshrouded", "proxy_dll": "dbghelp.dll",
                 "ini": {("Libraries", "NvngxDlssPath"): "dbghelp.dll"},
                 "env": ["PROTON_FORCE_NVAPI=1"]},
     ```

   - Add `proxy_dll(appid)` to read a profile's preferred OptiScaler proxy.
   - `PROTON_FORCE_NVAPI=1` lives only in the Enshrouded profile's `env`; `EXTRA_ENV_TOKENS` is only for legacy pre-0.8.17 launch-option cleanup, and Enshrouded is a new profile.

3. **`plugin/tests/test_vulkan.py`**
   - Regression tests for `observed_api`: a probe-only Enshrouded-shaped log returns `"vulkan"`; appending a post-probe `hkD3D12CreateDevice` returns `"dx12"`; `gamecheck.verdict(..., observed=...)` returns `vulkan: True` for mixed DX12+Vulkan markers; DX11 evidence still wins over the Vulkan config line.
   - Tests for the Enshrouded profile: `EXES["enshrouded.exe"]`, `proxy_dll("1203620")`, `env_tokens`, `ini_overrides`, `sgsr3.ini_values(...)[("Libraries", "NvngxDlssPath")]`, and `dll_override_token("dbghelp.dll") == 'WINEDLLOVERRIDES="dbghelp=n,b"'`.

#### Why each piece is needed

- **`observed_api` fix:** Enshrouded's binary contains both `dx12` and `vulkan` markers, so `gamecheck.runs_vulkan()` needs either a `-vulkan` launch switch or `observed == "vulkan"`. Without this fix Vela always sees `observed="dx12"`, stores `"vk": false`, and never adds `VELA_VK_SPOOF_GPU=nvidia` / `VELA_VK_FSR4=1`; Enshrouded then reports `Skipping DLSS on non-Nvidia GPU` and Vela's `fsr4fast` model never sees the DLSS input it hooks.
- **`dbghelp.dll` proxy:** Enshrouded statically imports `dbghelp.dll`, but loads `dxgi.dll` late (enumerating display/HDR info), after its own NGX loader has already run. Using `dbghelp.dll` loads OptiScaler at process start, before `NVSDK_NGX_VULKAN_*`/`nvngx` calls.
- **`PROTON_FORCE_NVAPI=1`:** Armada/Proton removes `nvapi64.dll` when no `nvidia` kernel module is present (`No NV driver found, disabling nvapi`), so OptiScaler's `possibleNvidia` check (`isNvidiaViaNvapi`) fails and it sets `DLSSEnabled = false` even though `VELA_VK_SPOOF_GPU=nvidia` reports an NVIDIA Vulkan device. Forcing NVAPI installs Proton's `nvapi64.dll` and makes OptiScaler log `Enabling DLSS` and `Upscaler support - ... dlss: true`.
- **`Libraries/NvngxDlssPath=dbghelp.dll`:** Enshrouded requests `nvngx.dll` / `nvngx_dlss.dll` directly. Pointing `NvngxDlssPath` at the already-loaded OptiScaler proxy makes `LoadLibraryCheckW` return OptiScaler's module for `nvngx_dlss.dll` too (it also intercepts the `nvngx.dll` request), so the game's NGX Vulkan calls land in OptiScaler's `NVNGX_DLSS_Vk` implementation.

For an existing kit created with `dxgi.dll`, the proxy must be switched to `dbghelp.dll` (Vela's per-game Proxy DLL selector or `sgsr3-overrides.json`) or the kit recreated. Fresh setups get `dbghelp.dll` from the profile.


### Validation on Odin 3 (Adreno 830 / Turnip / Armada OS)

Environment: AYN Odin 3, Snapdragon 8 Elite / Adreno 830, Turnip (Mesa `27.0.0-devel`), Armada OS, Vela `0.32.1`, OptiScaler `v10.0.0-dev (b995e68e)`, `droiddeck-proton` `11.0-100`, Enshrouded AppID `1203620` build `27410447`.

#### Before

- `sgsr3.observed_api(OptiScaler.log)` on the real Enshrouded log returned `dx12`; `gamecheck.verdict` had no `vulkan` key.
- `npu/1203620.json`: `"vk": false`; Enshrouded process env had `VELA_NPU=1` but no `VELA_VK_SPOOF_GPU=nvidia` / `VELA_VK_FSR4=1`.
- Enshrouded log:
  - `Vulkan device 0 (Turnip Adreno (TM) 830)`, `vendor id : 0x00005143`
  - `[graphics] Skipping DLSS on non-Nvidia GPU`
  - `[vulkan] Disabling XeSS support on non-Intel devices for now.`
- Vela status: `st.neverAsked` — *"The game never asked for upscaling with the input Vela uses."* (game was set to FSR 3; Vela's FSR 4/FSR 4 Fast Vulkan path only hooks the DLSS NGX Vulkan path).

#### After the `observed_api` fix + Vulkan spoof tokens

- Enshrouded log:
  - `Vulkan device 0 (NVIDIA GeForce RTX 4090)`, `vendor id : 0x000010de`
  - `DLSS GetFeatureRequirements succeeded`
  - `DLSS GetFeatureDeviceExtensionRequirements succeeded, device extensions supported, adding them`
  - `[E] [graphics] NVIDIA NGX not available on this hardware/platform, info: NVSDK_NGX_Result_FAIL_FeatureNotSupported`
- OptiScaler log: loaded as `dxgi.dll`; no `NVSDK_NGX_*` calls; `Detected GPUs ... Upscaler support - fsr4: false, dlss: false`.

#### After `dbghelp.dll` proxy (without forced NVAPI / `NvngxDlssPath`)

- OptiScaler log: `CheckWorkingMode OptiScaler working as dbghelp.dll, system dll loaded`; still `Upscaler support - ... dlss: false` and `CheckUpscalerFiles nvngx.dll not found!`
- Enshrouded still logged `NVSDK_NGX_Result_FAIL_FeatureNotSupported`, DLSS absent from the menu.

#### Final (this PR) — `dbghelp.dll` proxy + `PROTON_FORCE_NVAPI=1` + `NvngxDlssPath=dbghelp.dll`

OptiScaler log (persistent kit log):
```text
[I]  Libraries.NvngxDlssPath: dbghelp.dll
[I] DllMain nvngx_dlss.dll override found at D:\steamapps\common\Enshrouded\dbghelp.dll
[I]  Enabling DLSS
[I] CheckWorkingMode OptiScaler working as dbghelp.dll, system dll loaded
[I]  Detected GPUs:
                      NVIDIA GeForce RTX 4090
                          vendorId: 10DE, deviceId: 2684, VRAM: 11216MB
                          dxgi is dxvk: true, d3d12 is vkd3d-proton: true
                          Upscaler support - fsr4: false, dlss: true
[I] LoadLibraryCheckW nvngx call: D:\steamapps\common\Enshrouded\nvngx.dll, returning this dll!
[I] NVSDK_NGX_VULKAN_GetFeatureDeviceExtensionRequirements returning 3 device extensions
[I] NVSDK_NGX_VULKAN_Init_Ext2 AppId: 102383011
[I] NVSDK_NGX_VULKAN_Init_Ext2 SDK: 15
[I] NVSDK_NGX_VULKAN_Init_Ext2 InInstance exist!
[I] NVSDK_NGX_VULKAN_Init_Ext2 InPD exist!
[I] NVSDK_NGX_VULKAN_Init_Ext2 InDevice exist!
[I] NVSDK_NGX_VULKAN_Init_Ext2 InGDPA exist!
[I] NVSDK_NGX_VULKAN_Init_Ext2 InGIPA exist!
[I] Enable Vela VK defer: mode 1 (auto); the Vulkan hooks track the game's command buffers from now
```

Enshrouded log:
```text
[I 00:00:01,132] [graphics] Vulkan device 0 (NVIDIA GeForce RTX 4090):
[I 00:00:01,132] [graphics] - vendor id     : 0x000010de
[I 00:00:01,592] [graphics] DLSS GetFeatureRequirements succeeded
[I 00:00:01,592] [graphics] DLSS GetFeatureDeviceExtensionRequirements succeeded, device extensions supported, adding them
[I 00:00:01,601] [graphics] Created Vulkan device!
[I 00:00:01,606] [graphics] NGX DLSS flag NVSDK_NGX_Parameter_SuperSampling_Available is available
[I 00:00:01,606] [graphics] NGX DLSS flag NVSDK_NGX_Parameter_SuperSampling_FeatureInitResult is succeeded
...
[I 00:00:24,638] [g38_options] changed 'graphics.render.antiAliasing' from 'Fsr3' to 'Dlss'
```

`layer-1203620.log`:
```text
[vela-npu 60027 ...] FSR 4 handshake served (first call vkGetPhysicalDeviceProperties2KHR): driverInfo gets ' | VELA layer 17 fsr4dev'
```

Outcome:
- **DLSS now appears in Enshrouded's Graphics settings** and is selectable; the game's log shows `NGX DLSS flag NVSDK_NGX_Parameter_SuperSampling_Available is available` and `FeatureInitResult is succeeded`.
- At the time of writing the game had returned to the main menu after selecting `Dlss`; Vela's `Vela live: handle ... model fsr4fast` / `Vela NPU: on` and per-frame NPU job counters are expected once a scene creates/evaluates the DLSS feature (layer handshake is already present).

#### Test suite

Run from `assets/vela/plugin`:

```text
python3 -I tests/test_vulkan.py          -> test_vulkan: OK
python3 -I tests/test_vk_switch.py       -> test_vk_switch: OK
python3 -I tests/test_vk_allow.py        -> test_vk_allow: OK
python3 -I tests/test_presets.py         -> test_presets: ok
python3 -I tests/test_v024_ux_helpers.py -> test_v024_ux_helpers OK
python3 -I tests/test_cp4_env.py         -> test_cp4_env OK
```

Also verified on `odin3` that `observed_api` on the real Enshrouded `OptiScaler.log` returns `vulkan` with the patched module.


### Files changed

- `plugin/py_modules/sgsr3.py` — `observed_api()` probe handling; profile fallback in `proxy_dll()`.
- `plugin/py_modules/profiles.py` — Enshrouded profile, `proxy_dll(appid)` helper, `EXES["enshrouded.exe"]`.
- `plugin/tests/test_vulkan.py` — regression tests for the probe-log API detection and Enshrouded profile.

### Notes

- The `PROTON_FORCE_NVAPI=1` env is required on Armada/Proton without an NVIDIA kernel driver; on systems with a real NVIDIA driver the regular Proton NVAPI path already enables `DLSSEnabled`, and `PROTON_FORCE_NVAPI` is harmless.
- The profile sets `proxy_dll` for fresh kit setups. Existing kits keep their remembered `proxy_dll` (`dxgi.dll`) until the user selects `dbghelp.dll` in Vela's per-game Proxy DLL selector / `sgsr3-overrides.json` or recreates the kit.
- `NvngxDlssPath` is profile-specific and points at the proxy filename (`dbghelp.dll`). If Vela ever derives `NvngxDlssPath` automatically from `proxy_dll`, the profile key could be dropped.

### Checklist

- [x] `observed_api()` no longer counts OptiScaler's own pre-`Detected GPUs:` `hkD3D12CreateDevice` probe as DX12
- [x] Enshrouded profile: `dbghelp.dll` proxy, `PROTON_FORCE_NVAPI=1`, `Libraries/NvngxDlssPath=dbghelp.dll`
- [x] Regression tests added; Vela test files pass
- [x] Live validated on Odin 3: DLSS option present and selected; Enshrouded `NGX DLSS ... Available` / `FeatureInitResult is succeeded`; OptiScaler intercepts NGX Vulkan calls


