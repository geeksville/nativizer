# PR draft: Vela — VK hand-back keeps the game's root signatures (drops the 0-parameter dummy)

- **Fork:** https://github.com/geeksville/vela
- **Branch:** `pr-vela-vk-handback` at `1c41734` + `2e13642`, based on upstream `zrprod9-cmyk/vela:main` `e724952` (`Vela 0.32.1`)
- **Open PR:** https://github.com/zrprod9-cmyk/vela/compare/main...geeksville:pr-vela-vk-handback?expand=1
- **Files changed:**
  - `interceptor/src/ext_upscalers.cpp` (Fsr4::RebindGameHeaps)
  - `fork/base-b/patches/0078-VK-hand-back-drop-the-0-parameter-dummy-root-signature.patch` (new)
  - `fork/base-b/patches.md5`

---

## PR body

### Summary

Note: I also auto-uploaded crash log `vela-h887tq` when this happened, and then dug into it locally — hopefully this saves you some time.

The FSR 4 VK hand-back (and the SGSR3/ANF VK bridges) bound a 0-parameter dummy root signature on the game's
command list after the provider ran, relying on the game to re-set its own root signature afterwards (the NGX
contract). A game that does not — AETHUS (UE 5.4, `StrikeTheEarth-Win64-Shipping.exe -dx12`) — is left with the
dummy bound and its next root-descriptor set fails vkd3d-proton's `assert(index < root_signature->parameter_count)`,
aborting the game on the first upscaled frame.

Fix: stop binding the dummy root signature in the four VK bridges (keeping the dummy descriptor heaps), and in the
interceptor's `Fsr4::RebindGameHeaps()` bind the dummy on the compute binding only (`RestoreGameState()` restores
the game's compute root signature, not graphics).

### Root cause

`Fsr4VkBridge::HandHeapsBack()`, `SGSR3FastVk::HandHeapsBack()`, `SGSR3StudentVk::HandHeapsBack()` and
`AnfVkBridge::HandHeapsBack()` ended with:

```cpp
ID3D12DescriptorHeap* h[2] = { _dummyHeap[0], _dummyHeap[1] };
cl->SetDescriptorHeaps(2, h);
if (_dummyRs)
{
    cl->SetComputeRootSignature(_dummyRs);
    cl->SetGraphicsRootSignature(_dummyRs);
}
```

`_dummyRs` is `CreateDummyRootSignature()`, a root signature with `NumParameters = 0`. `SetGraphicsRootSignature()`
replaces the game's graphics root signature in vkd3d-proton, and nothing puts it back: the game (UE5's RHI) still
believes its own root signature is bound, so it issues its usual `SetGraphicsRootConstantBufferView()` /
`SetGraphicsRootShaderResourceView()` / `SetGraphicsRootUnorderedAccessView()` for its per-draw constants. The
index is out of range for a 0-parameter signature, vkd3d-proton's `root_signature_get_parameter()`
(`libs/vkd3d/command.c:830`) asserts and calls `abort()`.

Reproduced on AYN Odin 3 (Armada OS, armada-proton `11.0-20261203-7`, Vela kit `vela-0.27.1 base B`, `dxgi.dll`
md5 `8500393b…`):

- `Saved/Crashes/UECC-Windows-C74E2D9B4F216B2ECB9FE381412540F5_0000/CrashContext.runtime-xml`:
  `CrashType=Assert`, `ErrorMessage="Abort signal received"`, crashing thread `RHIThread`, PCallStack
  `ucrtbase` abort ← `d3d12core +0x6bb298` ← `d3d12core +0x387ea0` ← `d3d12core +0x6f7518`.
- The loaded `d3d12core.dll` (minidump: base `0x6ffff5ed0000`, size `0x8ee000`) is armada-proton's
  `vkd3d-proton/aarch64-windows/d3d12core.dll`; `0x387dc0` is
  `d3d12_command_list_set_root_descriptor` → inlined `root_signature_get_root_descriptor` with the assert strings
  `index < root_signature->parameter_count` and the CBV/SRV/UAV parameter-type check.
- `OptiScaler.log` ends right before the crash with
  `HandHeapsBack Vela FSR 4 VK: descriptor heaps + root signature handed back to vkd3d-proton after the provider`
  / `Done Vela FSR 4 VK: first frame dispatched (…)`; the NPU layer is healthy (`NPU UP: gen 1, 2 tensors, …`).

The interceptor's `Fsr4::RebindGameHeaps()` has the same pattern for its graphics binding:

```cpp
cl->SetDescriptorHeaps(n, dummy);
if (_dummyRs)
{
    cl->SetComputeRootSignature(_dummyRs);
    cl->SetGraphicsRootSignature(_dummyRs);
}
if (RestoreGameState(cl) == 0) { … }
```

but `RestoreGameState()` only records and replays the game's **compute** state (it was written for FSR 3.1's
D3D12 FFX passes). The graphics root signature stays `_dummyRs`. (RE4 happens to re-set its graphics root
signature; a game that does not would hit the same assert.)

### Fix

- **`fork/base-b/patches/0078-…patch`** (applies on OptiScaler `6de775c5` + base-B 0000–0077): remove the
  `SetComputeRootSignature(_dummyRs)` / `SetGraphicsRootSignature(_dummyRs)` block from all four VK bridges,
  the now-unused `_dummyRs` members/creation/release, and `VelaDx12::CreateDummyRootSignature()` from
  `Dx12Unwrap.h`. Keep the two dummy descriptor heaps.
- **`interceptor/src/ext_upscalers.cpp`**: `Fsr4::RebindGameHeaps()` binds the dummy to the compute binding
  only (comment explains why).
- **`fork/base-b/patches.md5`**: checksum of the new patch.

Why the dummy heaps are enough (and note on `VK_EXT_descriptor_heap`):

- The providers' D3D12 work is compute-only and, except `Fsr4VkBridge`'s depth flip (`DI_Dx12`), does not touch a
  D3D12 root signature at all. The graphics root signature is never changed.
- When the depth flip does run, it leaves `DI_Dx12`'s own compute root signature bound; the game's next
  `SetComputeRootSignature` is already a change for vkd3d-proton (`bindings->root_signature != root_signature`),
  so no dummy is needed to make it dirty.
- vkd3d-proton's `BeginVkCommandBufferInterop` calls `d3d12_command_list_invalidate_all_state()` (pipeline and
  root parameters of both bindings). `HandHeapsBack` then sets the dummy heaps: `SetDescriptorHeaps` invalidates
  their root parameters again with the game's own root signatures, and the game's next `SetDescriptorHeaps`
  (dummy → game VA) sets `global_heap_dirty` and re-binds the game's heap/buffer.
- Regarding the original comment about `VK_EXT_descriptor_heap` / `vkCmdPushDataEXT` forward-compatibility on
  VKD3D-Proton 3.2+: if future vkd3d-proton ever requires re-binding the root signature itself after interop, it
  cannot leave a 0-parameter dummy bound without also restoring the game's real root signature afterwards (e.g.
  via OptiScaler's `D3D12Hooks::RestoreRoot()` or tracking/replaying both compute and graphics signatures) —
  otherwise any title that does not re-issue `SetGraphicsRootSignature` after `Evaluate` will hit this assert.

### Validation

- `cd fork/base-b/patches && md5sum -c ../patches.md5` → all 79 patches OK (`0078-…patch` md5 `d1be10ea…`).
- Built the patched base-B tree with `arm64ec/build.sh` (llvm-mingw `20260908` in container): 0 compile failures,
  `OptiScaler.dll` 25,765,376 bytes, `IMAGE_FILE_MACHINE_ARM64EC`, sha256 `dabe5df0…`.
- **On-device (AYN Odin 3, Armada OS)**: installed the rebuilt `OptiScaler.dll` and launched AETHUS (`2541530`)
  with `-dx12` via Steam. `OptiScaler.log` recorded
  `HandHeapsBack Vela FSR 4 VK: descriptor heaps handed back to vkd3d-proton after the provider` →
  `Done Vela FSR 4 VK: first frame dispatched …`; the game ran past the main menu and in-game without crashing
  (previously aborted 3–7 s after the first FSR 4 frame on `index < root_signature->parameter_count`). The
  default DX11 launch (without `-dx12`) also ran cleanly.

### Notes

- In `interceptor/src/ext_upscalers.cpp`, `Fsr4::RebindGameHeaps()` still binds `_dummyRs` on compute before
  `RestoreGameState(cl)` so the compute restore is always seen as a change; if you prefer to guard that on a
  recorded compute root signature (or drop `_dummyRs` from the interceptor too), happy to adjust.
- OptiScaler's `D3D12Hooks::RestoreRoot()` path (`RestoreComputeSignature` / `RestoreGraphicSignature` in
  `NVNGX_DLSS_Dx12.cpp`) is untouched by this change.
