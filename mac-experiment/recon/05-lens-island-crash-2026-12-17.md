# Len's Island (1335830) — startup SIGSEGV, root cause (2026-12-17)

Second Machlator target, and the first that is **not** No Man's Sky: a **Unity 2021.3.45f2
Mono** game (`Len's Island.app`, Frameworks `UnityPlayer.dylib` + `libmonobdwgc-2.0.dylib`).
Launched through Steam with the dev compat tool (`machlator-dev` = submodule + `patches/`).
It crashed ~13 s into startup, after `SteamAPI_Init` and the game's `Loading save files...`,
presenting **no frame at all**.

Everything below comes from that one launch's logs
(`…/compatdata/1335830/machlator/logs/machlator_2026-12-17_22-26-15.log`, `…_unity.log`) and
the matching `systemd-coredump` core (PID 138308).

## What the crash report says

```
[CRASH SIGNAL 11 code 1] thread 138308 'tid_21c44' addr=(nil) SP=0xffff7edfd9c0 x0=0xffffaf1f6420 ...
  PC: 0x0 (<unknown>)
  LR: 0xffff5967fcc8 (<unknown>)
  #00 0xffff5967fb18 (<unknown>)   #01..#04 0xffff5967…   #23 0xffff59677624 (<unknown>)
  #06 libmonobdwgc-2.0.dylib + 0x10f3c   #07 mono_runtime_invoke+0x144   #08 mono_runtime_invoke+0x64
  #09..#19 UnityPlayer.dylib + …
```

* The crash is on the **main thread** (`tid_21c44` = PID 138308).
* `PC = 0` — an indirect call jumped to address 0.
* The "unknown" frames (LR and `#00..`) are all inside `0xffff59670000..0xffff59680000`, which
  the core's program headers show as a 64 KiB **`RWE`** page: **Mono JIT-compiled managed code**.
* The stack goes out through **`mono_runtime_invoke`** — the Unity → managed entry.

## What the code at the fault does

The core's bytes at `LR - 0x44`… disassemble (capstone) to:

```
0xffff5967fca8: mov  x4, #0x817c
0xffff5967fcac: movk x4, #0x5001, lsl #16
0xffff5967fcb0: movk x4, #0xffff, lsl #32      ; x4 = 0xffff5001817c
0xffff5967fcb4: ldr  x0, [x29, #0x10]          ; hclient
0xffff5967fcb8: ldr  x1, [x29, #0x18]
0xffff5967fcbc: ldr  x2, [x29, #0x28]
0xffff5967fcc0: ldr  x3, [x29, #0xc8]          ; version string
0xffff5967fcc4: blr  x4                        ; SteamAPI_ISteamClient_GetISteamRemotePlay
0xffff5967fcc8: str  x0, [x29, #0xe0]          ; <- LR
```

`0xffff5001817c` is exactly the address the log recorded for
`SteamAPI_ISteamClient_GetISteamRemotePlay` (`dlsym(handle, 'SteamAPI_ISteamClient_…')`), i.e.
the managed code calls Steam to set up **Steam Remote Play**. That function, in the game's own
`steam_api.dylib`, is a 3-instruction tail-call thunk:

```
ldr x8, [x0]            ; x8 = client->vtable   (x0 = the wrapped SteamClient021, 0xffffaf1f6420)
ldr x4, [x8, #0x130]    ; x4 = vtable[0x130/8] = slot 38
br  x4                  ; tail branch -> stays in the JIT frame (so LR is the JIT's return address)
```

The neighbouring thunks in the same dylib give the real slot numbers: `GetISteamInput` = 36
(`[x8,#0x120]`), `GetISteamParties` = 37 (`[x8,#0x128]`), `GetISteamRemotePlay` = 38
(`[x8,#0x130]`).

## Root cause

`patches/nms/fixes/0015` (the Steam Input / Steam Deck glyph wrapper) replaces every
`ISteamClient*` vtable with its own:

```cpp
struct WrappedClient { void* obj; void* vtable[40]; void* orig[40]; };
const int nslots = ver_num >= 20 ? 38 : (ver_num >= 18 ? 37 : 34);
for (int i = 0; i < nslots; ++i) { w->vtable[i] = vt[i]; ... }   // <-- only the first 38
```

For `SteamClient021` that copies slots **0..37** and leaves **slot 38 = NULL** (and 39).
Reading the wrapper object out of the core confirms it:

```
w = 0xaaab0b9c4ad0
  obj          = 0xffffaf1f6420                (the SteamClient021)
  vtable[ 0]   = 0xfffface9a0d8 ┐
  vtable[12]   = 0xaaaad9663338 │ our GetISteamGenericInterface thunk
  vtable[34]   = 0xaaaad9663434 │ our GetISteamInput thunk (slot 34 = GetISteamVideo here!)
  vtable[37]   = 0xfffface9c438 │
  vtable[38]   = 0x0            <-- NULL  <- GetISteamRemotePlay
  vtable[39]   = 0x0            <-- NULL
  orig[ 0]     = 0xfffface9a0d8 (the real entries it copied)
```

So the first call through slot 38 (`br x4` with x4 = 0) faults at `PC = 0`. No Man's Sky never
touches `SteamRemotePlay`, so the gap survived all the NMS work; Len's Island asks for it and
dies.

## Fix

`patches/lensisland/fixes/0001-steam-copy-the-whole-ISteamClient-vtable-so-no-slot-i.patch`:
copy the whole real vtable (64 slots — more than any `ISteamClient` version has) and only
replace the accessors whose `(user, pipe, version)` ABI we intercept, so no real slot is ever
left NULL. It also intercepts `GetISteamInput` at slot **36** (the `SteamClient021` layout)
in addition to 34 (the 1.64 header's number) — both are `ISteamX(user,pipe,version)`, so the
thunk is ABI-correct at either. The submodule stays pristine; the series is applied after
`patches/nms/` by `tools/build-machlator.sh`.

**Validated on `odin3`**: `tools/build-machlator.sh --install` built the series (`116/116`) and
installed `machlator-dev` (`0.4.58-dev+g5de3795`, sha256 `e1895fc6…`); a Steam launch
(`steam -applaunch 1335830`) then ran with **no crash signal** and reached
`Present frame #840` (1.26 M draws) — past the old `PC = 0`. The wrapper still logs
`wrapped SteamClient021 (…) to intercept ISteamInput`, i.e. the fix (not the workaround)
is what is running.

## Immediate workaround (no rebuild)

The wrapper is opt-in: `MACHLATOR_CONTROLLER_TYPE=none` makes `wrap_client_vtable()` return
before it touches the client, so the game keeps its real vtable. Steam launch options:
`MACHLATOR_CONTROLLER_TYPE=none %command%`.

## How to reproduce the evidence

```sh
# the crash ran through Steam; the log + core are the artefacts
ssh odin3 'ls ~/.local/share/Steam/steamapps/compatdata/1335830/machlator/logs/'   # or the SD-card library
ssh odin3 'coredumpctl list | tail'                                                # SIGSEGV for machlator-dev
ssh odin3 'coredumpctl info <PID>'                                                 # command line, unit, signal
```

Core analysis used: `readelf -l` (the `RWE` 64 KiB JIT page), a tiny PT_LOAD reader for the
wrapped vtable and the faulting bytes, capstone for the JIT/`steam_api.dylib` disassembly, and
`tools/symbolize.py`'s Mach-O reader for `libmonobdwgc` (`mono_runtime_invoke`).
