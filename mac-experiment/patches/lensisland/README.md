# patches/lensisland — Len's Island (appid 1335830) on Machlator

Len's Island is the second Machlator target (`patches/nms` is No Man's Sky) and its own
patch series, applied by `tools/build-machlator.sh` **after** `patches/nms/` (the shared
engine series). Unlike NMS (a custom engine) this is a **Unity 2021.3 Mono** game, so it
exercises the Mono runtime, the `Rewired`/Steam input path and the Steam client in ways
the NMS work did not.

| Patch | Purpose | Status |
| --- | --- | --- |
| `fixes/0001-steam-copy-the-whole-ISteamClient-vtable-so-no-slot-i.patch` | The Steam Input wrapper (`patches/nms/fixes/0015`) replaced the game's `ISteamClient` vtable with a `void* vtable[40]` and copied only a guessed prefix (`nslots = 38` for `SteamClient020+`, i.e. slots 0..37), leaving slot 38 (and 39) NULL. Len's Island calls `SteamAPI_ISteamClient_GetISteamRemotePlay`, whose `steam_api.dylib` thunk is `ldr x8,[x0]; ldr x4,[x8,#0x130]; br x4` — slot **38** — so `br x4` went to address 0 and the process died at `PC = 0` during startup. Copies the whole real vtable (64 slots) and also intercepts `GetISteamInput` at slot 36 (the `SteamClient021` layout) | **validated on `odin3`**: with the fix installed the game boots past Steam init and renders (`Present frame #840`, 1.26 M draws, no crash signal) |

The first crash was captured from a Steam launch (`Machlator DEV`) and analysed from the
`systemd-coredump` core; the evidence and the exact offsets are in
`recon/05-lens-island-crash-2026-12-17.md`.

## Immediate workaround (no rebuild)

`MACHLATOR_CONTROLLER_TYPE=none` makes `wrap_client_vtable()` return before it touches the
client (the wrapper is opt-in), so the game gets its real vtable and starts. Set it in the
game's Steam launch options, e.g. `MACHLATOR_CONTROLLER_TYPE=none %command%`.
