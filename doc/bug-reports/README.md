# Bug reports (drafts)

Drafted from the Eden Crafters investigation (`doc/plans/eden-fex-crash.md` §15–§17).
Both are ready to be turned into upstream issues/MRs; the evidence they cite is in
that plan document and in the git-ignored `artifacts/eden-fex-debug/` captures.

| report | target | summary |
| --- | --- | --- |
| [`mesa-freedreno-submit-bo-table-uaf.md`](mesa-freedreno-submit-bo-table-uaf.md) | Mesa / freedreno (gitlab.freedesktop.org/mesa/mesa) | `submit->bo_table` is used from Mesa's threaded-context worker (`gdrv0`) while/after that submit is destroyed ⇒ SIGSEGV in `hash_table_search()`; main already grew the flush serialisation that 26.3.1 lacks |
| [`wine-arm64-segv-handler-no-teb.md`](wine-arm64-segv-handler-no-teb.md) | wine (gitlab.winehq.org/wine/wine) / Armada's wine patches | `aarch64-unix` `segv_handler` double-faults when the fault arrives on a thread without a TEB (`NtCurrentTeb()` → NULL), hiding the real fault and producing no log at all |
| [`pr-vela-enshrouded.md`](pr-vela-enshrouded.md) | Vela (`zrprod9-cmyk/vela`) PR draft — fork `geeksville/vela:pr-enshrouded` | `observed_api()` counts OptiScaler's GPU probe as DX12 (Enshrouded stays off the Vulkan FSR4 path); Enshrouded profile needs `dbghelp.dll` proxy, `PROTON_FORCE_NVAPI=1`, `NvngxDlssPath=dbghelp.dll` |
| [`pr-vela-fgeable.md`](pr-vela-fgeable.md) | Vela (`zrprod9-cmyk/vela`) PR draft — fork `geeksville/vela:pr-vela-fgeable` | FG-off games kept getting `VK_LAYER_VELA_npufg` standby because the FG manifest stayed after the last FG game was disabled; keep manifest/standby only for games with `fg: true` |
| [`valheim-bug.md`](valheim-bug.md) | Machlator (`K1rAQu/Machlator`) — PR [#128](https://github.com/K1rAQu/Machlator/pull/128), branch `geeksville/Machlator:pr-valheim` | Direct-swapchain presents ignored `CAMetalLayer.pixelFormat = BGRA8Unorm_sRGB (81)` and drew into a `VK_FORMAT_B8G8R8A8_UNORM (44)` swapchain (`pso c0=50 -> pass c0=44`), decoding sRGB on read without re-encoding on write (luma 56 → 16). Fixed in `patches/common/fixes/0001` (sRGB swapchain + composite fallback) |

Related local tooling: `tools/wine-segv-teb-guard.py` + `tools/wine-patch-build.sh`
(wine mitigation, tested), `tools/mesa-fix-build.sh` + `tools/mesa-main-build.sh`
(Mesa builds for A/B testing), `tools/core-dump-map.py` (core → module/offset).
