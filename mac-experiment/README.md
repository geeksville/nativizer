# mac-experiment — macOS arm64 games on Armada ARM64 (Machlator)

A subproject of `nativizer`: the playground for **"AI-assisted ports to ARM"**.
It tracks [`K1rAQu/Machlator`](https://github.com/K1rAQu/Machlator) as a git
submodule (`machlator/`) — a runtime that runs *native Apple-silicon Mac games*
on an ARM64 handheld by supplying the Darwin/ObjC/AppKit layer and translating
Metal to Vulkan. No CPU emulation is involved.

The first target is **No Man's Sky** (appid `275850`), installed on the Odin 3 and
currently showing a black screen.

| File | What |
| --- | --- |
| `PLAN.md` | The staged plan: triage → fault diagnosis → fix → menu → playable → upstream → generalize, with gates and risks |
| `recon/00-original-brief.md` | The request that started this subproject (verbatim) |
| `recon/01-baseline-triage-2026-12-17.md` | What the first evening found: the symbolized crash stack, the deadlocking guest handler, what was excluded (Vela, Steam chain, driver) |
| `recon/02-fault-2026-12-17.md` | **Stage 1 result**: the runtime's own fault report and its symbolization — the SIGSEGV is in `mlr_objc_lookup_imp` (objc dispatch), `cur->methods.find("level")` on a class pointer the runtime never created; **Stage 2**: the four fixes and what the logs then showed (the window was freed) |
| `recon/03-boot-log.md` | Stage 3's iteration log: every blocker between "no longer crashes" and the menu; the open one is the startup stall |
| `patches/nms/` | Our patch series on top of the submodule (never in the submodule itself), split into `fixes/` (`pr-nms-boots`) and `debug/` (`pr-nms-debug`); `README.md` there tracks both, with the reviewer's feedback applied |
| `patches/lensisland/` | Len's Island (1335830), a **Unity/Mono** target — the second game, whose series is applied after `patches/nms/`; see `patches/lensisland/README.md` and `recon/05-lens-island-crash-2026-12-17.md` |
| `patches/common/` | General Darwin/CoreFoundation/Foundation fixes that apply standalone on upstream `main` and benefit all games (`dladdr`, `___clear_cache`, `MAP_JIT` reservation tracking, mutable `CFString` + encoding handling, `Info.plist` `<array>` parsing, `NSBlockOperation`); see `patches/common/README.md` |
| `tools/nms.sh` | Workstation wrapper: `run`, `collect`, `symbolize`, `steam` |
| `tools/run-nms.sh` | On-device runner (clean env, Vela off, timeout, artefacts) |
| `tools/symbolize.py` | `No Man's Sky+0x…` → symbol (the game keeps 1.17 M symbols); `machlator+0x…` with an unstripped build |
| `tools/build-machlator.sh` | Builds an **unstripped** runtime from the submodule + `patches/nms/` in upstream's cross image; `--install` adds it as the `machlator-dev` compat tool |
| `tools/build-vela-fsr4.sh` | Builds **Vela's FSR 4 provider for aarch64** (`libvela_fsr4.so`, what upstream PR #71's `kImplVela4` loads) from Vela's `provider/` sources; `--install` stages the library and its `fsr411` asset bundle where Machlator looks for them |
| `patches/nms/` | Our patch series on top of the submodule (never in the submodule itself) |
| `machlator/` | Upstream submodule — read-only for us |
| `artifacts/` | Git-ignored run logs, symbolized stacks, builds |

## Quick start

```sh
# reproduce the black screen off-Steam and collect the evidence (~40 s)
tools/nms.sh run 40

# what the frames mean
tools/nms.sh symbolize 0x3171108 0x3debf4
#   0x3171108 -> -[WindowNotificationHelper initialize:]+0x1ec
#   0x3debf4  -> HandleSignal(int)+0x188

# a runtime that reports a guest-handled fault (patches/nms/debug/0001), unstripped, as
# the "Machlator DEV (macOS arm64)" compat tool; then run it with the trace on
tools/build-machlator.sh --install
TRACE_SIGNALS=1 \
  MACHLATOR_BIN=~/.local/share/Steam/compatibilitytools.d/machlator-dev/machlator \
  tools/nms.sh run 90

# facts about the device's compat tool
tools/nms.sh steam
```

Environment: `MAC_HOST` (default `odin3`), plus `SECS`, `DEBUG=0|1`, `VELA=on|off`
and `MACHLATOR_BIN` for a development build. Nothing is written into the game
depot; the game's own `FullLog.txt`/`No Man's Sky.log` are the only exceptions
(the game creates them itself).

## Vela's FSR 4 provider (opt-in)

Upstream PR #71 gives the MetalFX temporal scaler a fifth implementation (`kImplVela4`): the game's colour, depth
and motion images go to Vela's FSR 4.1.1 provider, loaded from a native `libvela_fsr4.so`. It is off unless
`MLR_VELA_FSR4=1`, and falls back to FSR 3.1 for a frame when the provider cannot run.

Vela's plugin ships that provider **only as a Windows DLL** (for OptiScaler) and reaches the NPU through its own
Vulkan *layer*, so Machlator's library has to be built here: `tools/build-vela-fsr4.sh --install` builds it and
stages it — with the `fsr411` shader/model bundle — in Vela's plugin directory, one of the three places
`vela_fsr4.hpp` looks.

| Launch option | What runs the network |
| --- | --- |
| `MLR_VELA_FSR4=1 %command%` | the **GPU** (the provider's own compute) |
| `MLR_VELA_FSR4=1 VELA_NPU=1 %command%` | the **Hexagon NPU**: `VELA_NPU=1` is what makes Vela's implicit layer `VK_LAYER_VELA_npu` load (its manifest sits in `~/.local/share/vulkan/implicit_layer.d/` and is enabled only by that variable) and hand the network to `fsr4npud` |

`VELA_NPUSR` / `VELA_NPUFG` enable Vela's other layers (super-resolution, frame generation) and `DISABLE_VELA_*`
turn them off. One catch: the layer's manifest lives in the **real** home (`~/.local/share/vulkan/implicit_layer.d`)
while Machlator redirects `HOME` to the game's Mac home, and the loader resolves that directory through
`XDG_DATA_HOME` first — which Steam's `machlator-tool` already exports, so a Steam/Game Mode launch needs nothing
extra, but an off-Steam run must set `XDG_DATA_HOME=$HOME/.local/share` or the layer is never found (the loader's
`VK_LOADER_DEBUG=info` output in stderr shows `Insert instance layer "VK_LAYER_VELA_npu"` when it is live). What a
run did is in its log: `Vela FSR 4: device prepared by the provider …` when it was loaded and accepted the device,
`Vela FSR 4 not loaded: …` / `… refused this device …` when it was not.

## Ground rules

- The submodule is **never patched in place**; our changes live in
  `patches/nms/` and are applied by the build script of the stage that needs them.
- Every claim must be reproducible with one command and a log in
  `artifacts/runs/<timestamp>/`.
- No PII (SteamIDs) and no game files in `recon/` or in upstream reports.
- The **dev base** is the submodule branch `upstream-pr71` = upstream `main`
  `5de3795` + [PR #71](https://github.com/K1rAQu/Machlator/pull/71) (the game's
  MetalFX temporal scaler through Vela's FSR 4, opt-in with `MLR_VELA_FSR4=1`),
  so the build script takes it as the base with no `--base` argument. Re-pin and
  drop the local branch once upstream merges #71.
- The device's **Vela** upscale/NPU layers change what Machlator sees (GPU spoof,
  `vkCmdDraw` hook); triage and benchmarks run with `VELA=off` unless the layer
  itself is the question.
