# AETHUS (2541530) crashes on launch with Vela on — FSR 4 VK provider leaves a 0-parameter dummy root signature bound

**Status:** root-caused 2026-12-21 on `odin3` (Armada OS, Adreno 830, armada-proton 11.0-20261203-7,
Vela kit `vela-0.27.1 base B`, `dxgi.dll` md5 `8500393b7644f14f63be1293cad3b01f`).
**Not** an NPU/driver/game fault — it is a Vela FSR 4 VK provider ↔ vkd3d-proton
root-signature hand-back bug.

## What the crash is

AETHUS (`appid 2541530`, Unreal Engine 5.4.4, `StrikeTheEarth-Win64-Shipping.exe`,
`-dx12`, vkd3d-proton under armada-proton) launches with the Vela kit on
(`WINEDLLOVERRIDES="dxgi=n,b"`, `VELA_NPU=1`) and aborts on the first frame that
Vela's FSR 4 VK provider handles.

The game's own UE crash report is in the proton prefix:
`.../AppData/Local/StrikeTheEarth/Saved/Crashes/UECC-Windows-C74E2D9B4F216B2ECB9FE381412540F5_0000/`

- `CrashContext.runtime-xml`: `IsAssert=true`, `CrashType=Assert`,
  `ErrorMessage="Abort signal received"`, crashing thread `RHIThread`
  (`ThreadID 540`); breadcrumbs `FRDGBuilder_Execute / Scene / PostProcessing`
  and `Translucency`.
- `PCallStack` (innermost first):
  ```
  ucrtbase                        + 137b34    (abort)
  ucrtbase                        + c076c / c3b80 / c3f04
  d3d12core                       + 6bb298    (vkd3d assert-fail helper, calls abort)
  d3d12core                       + 387ea0    (d3d12_command_list_set_root_descriptor -> root_signature_get_root_descriptor)
  d3d12core                       + 6f7518    (ARM64EC thunk back into game code)
  StrikeTheEarth-Win64-Shipping   + 28e2ed0 ...
  ```
- `UEMinidump.dmp` module list: `C:\windows\system32\d3d12core.dll`, base
  `0x6ffff5ed0000`, size `0x8ee000` = armada-proton's
  `files/lib/wine/vkd3d-proton/aarch64-windows/d3d12core.dll` (not the game's
  Agility SDK `D3D12/D3D12Core.dll`, 5.9 MB, nor the x86_64 vkd3d build).
- Disassembly of that DLL at `0x387dc0`/`0x387ea0` (aarch64) shows
  `d3d12_command_list_set_root_descriptor` → inlined
  `root_signature_get_root_descriptor` → `root_signature_get_parameter`, with the
  embedded assert strings
  `index < root_signature->parameter_count` and
  `p->parameter_type == D3D12_ROOT_PARAMETER_TYPE_CBV || ... SRV || ... UAV`
  (`vkd3d-proton/libs/vkd3d/command.c:830` and `:854`).

So the game called a root-descriptor setter (`SetGraphicsRootConstantBufferView` /
`SetGraphicsRootShaderResourceView` / `SetGraphicsRootUnorderedAccessView` —
graphics, RHIThread) with a root parameter index that is out of range for the
root signature vkd3d-proton currently has bound; vkd3d-proton's `assert` fired
(asserts are enabled in armada-proton's build) and `abort()` killed the process
(UE handled SIGABRT itself, so there is no cgroup core dump).

## Why vkd3d-proton had the wrong root signature

Vela's `OptiScaler.log` for the run (`homebrew/settings/upscale/kits/2541530/`):

```
19:34:05.559734  TryCreateOptiFeature Vela input: handle 1000000 created by DLSS input (1920x1080 -> 1920x1080 ...)
19:34:05.560682  Poll Vela live (Z:\tmp\vela-live\2541530.ini): model fsr4fast ... npu 2
19:34:05.590670  FinishInit Vela FSR 4 VK: FSR 4.1.1 VK INT8 context 1920x1080 -> 1920x1080 (hdr true, autoExp true, infClamp true, network every 1 frames)
19:34:11.524540  HandHeapsBack Vela FSR 4 VK: descriptor heaps + root signature handed back to vkd3d-proton after the provider
19:34:11.524607  Done Vela FSR 4 VK: first frame dispatched (colour fmt 122, depth fmt 130, mv fmt 83, out fmt 97) [colorPrep+infClamp]
```

(the log macros prepend `__FUNCTION__`, so `HandHeapsBack` / `Done` are the
`Fsr4VkBridge` methods). The NPU layer log shows a healthy connection and tensor
import, no errors:

```
[vela-npu 10174 563019.756] daemon 'fsr4npud_nf4_k1h' graph 'k1h_a' backend 1: dma-buf 33177600 B imported; in @0 8294400 B, out0 @8294400 8294400 B, out1 @0 0 B
Vela NPU layer: daemon connected
[vela-npu 10174 563019.782] NPU UP: gen 1, 2 tensors, connect+alloc+import 23.533 ms
```

The kit's `dxgi.dll` contains exactly one copy of the string
`descriptor heaps + root signature handed back to vkd3d-proton after the provider`.
In the fork's base-B series (`assets/vela/fork/base-b/patches/0072-...patch`,
`Fsr4VkBridge::HandHeapsBack`) that method does:

```cpp
ID3D12DescriptorHeap* h[2] = { _dummyHeap[0], _dummyHeap[1] };
cl->SetDescriptorHeaps(2, h);
if (_dummyRs) {
    cl->SetComputeRootSignature(_dummyRs);
    cl->SetGraphicsRootSignature(_dummyRs);
}
```

`_dummyRs` is `VelaDx12::CreateDummyRootSignature()` — a root signature with
`NumParameters = 0`. This is a "dirty the vkd3d-proton state" trick: it assumes
the game will re-set its own descriptor heaps **and root signature** after the
upscaler's `Evaluate` (the DLSS/NGX contract most games follow).

AETHUS's UE 5 RHI does not re-issue `SetGraphicsRootSignature` on that frame — it
still believes its own root signature is bound — and its next graphics command
is a root-descriptor bind with an index valid in its own root signature. Against
the 0-parameter dummy signature, `index < parameter_count` is false
(`root_signature_get_parameter`, `command.c:830`) → assert → abort.

The crash report was written at 19:34:18.0 (RHI thread contexts `PostProcessing`
and `Translucency`), seconds after the first FSR4 dispatch at 19:34:11.5; Steam
logged `Game process removed: AppID 2541530` at 19:34:23. No dmesg GPU fault /
IOMMU / reset messages, no NPU errors.

## Why it did not show before / what changed

- The launch on 2026-12-14 also had the kit on (launch.log 20:59, 21:02) and left
  no UE crash folder; the kit's `files/dxgi.dll` was rewritten on 2026-12-21 18:34
  (kit refreshed) and the `assets/vela` submodule was being worked on right then
  (branch `pr-dxgi-spoof-arm64ec`, commit `776ad2f` 18:47). AETHUS itself has not
  changed (`StrikeTheEarth-Win64-Shipping.exe` mtime 2026-12-14 16:32, buildid
  `23876433`). So the failure is sensitive to the Vela build/kit state, not the
  game.
- Newer Vela code in the repo (`assets/vela/interceptor/src/ext_upscalers.cpp`,
  0.32.1) already changed this path: `RebindGameHeaps()` now calls
  `RestoreGameState(cl)` after the dummy step, which replays the game's own
  heaps, root signature, PSO and every root argument through the original
  vkd3d-proton entry points — the same class of fix already used for FSR 3.1's
  leaked state in RE4. The base-B OptiScaler fork (installed `vela-0.27.1 base B`,
  patches 0001–0077, OptiScaler build dated 2026-12-14) has no `RestoreGameState`.

## Workarounds / fix

- Turn Vela off for AETHUS (or disable the FSR 4 VK / Universal Upscaling model
  for it) — the game runs normally without the provider's hand-back.
- **Fix implemented (2026-12-21, branch `pr-vela-vk-handback` in `assets/vela`):**
  branch off `origin/main` `e724952` (0.32.1) with commits `1c41734`
  (`interceptor: FSR 4 VK hand-back keeps the game graphics root signature`) and
  `2e13642` (`fork: VK hand-back: drop the 0-parameter dummy root signature
  (base-b 0078)`). The fork patch removes the `_dummyRs` block (and the
  `CreateDummyRootSignature` helper / members) from `Fsr4VkBridge`,
  `SGSR3Fast_Vk`, `SGSR3Student_Vk` and `AnfVkBridge`; the interceptor keeps the
  dummy only on the compute binding (where `RestoreGameState` restores the game's
  compute state and the dummy makes the restore a change). The dummy heaps stay:
  vkd3d-proton's `BeginVkCommandBufferInterop` already invalidates the pipeline
  and both bindings' root parameters, and `SetDescriptorHeaps` re-invalidates
  them with the game's own root signatures and re-binds the game's heap on its
  next call. PR draft: `doc/bug-reports/pr-vela-aethus-rootsig.md`.
  - **Validated:** build `OptiScaler.dll` 25,765,376 B (ARM64EC, sha256 `dabe5df0…`,
    `artifacts/vela-vk-handback/`, 0 compile failures); installed as the Vela plugin
    payload `plugins/upscale/assets/sgsr3/OptiScaler.dll` and AETHUS kit
    `kits/2541530/files/dxgi.dll` (backups in `~/backups/`); launched with `-dx12`:
    new log line `descriptor heaps handed back to vkd3d-proton after the provider`,
    first FSR 4 frame 20:04:31, game remained alive > 1 min (GPU 98 % busy), no new
    crash report (previously 3–7 s after the first frame). Note: the Vela plugin's
    `kit repaired` compares `kits/<appid>/files/dxgi.dll` against
    `plugins/upscale/assets/sgsr3/OptiScaler.dll`, so replacing only the kit file is
    overwritten on the next launch — replace the plugin payload too (reversible from
    the backups).

## Evidence locations

- Device: `/var/home/armada/homebrew/settings/upscale/kits/2541530/{OptiScaler.log,launch.json,state.json,stderr-20261221-193341.log}`,
  `npu/layer-2541530.log`, `sgsr3-logs/2541530-20261221-193411.log`,
  `reports/pending.json` (run flagged `short_run`).
- Proton prefix: `.../compatdata/2541530/pfx/drive_c/users/steamuser/AppData/Local/StrikeTheEarth/Saved/Crashes/UECC-Windows-C74E2D9B4F216B2ECB9FE381412540F5_0000/`
  (`CrashContext.runtime-xml`, `UEMinidump.dmp`, `Breadcrumbs_RHIThread_0/1.txt`).
- Loaded DLL: `compatibilitytools.d/armada-proton/files/lib/wine/vkd3d-proton/aarch64-windows/d3d12core.dll`
  (image size `0x8ee000`; crash RVAs `0x6bb298`, `0x387ea0`, `0x6f7518`).
