# Plan: an ARM64 `libsteamworks4j.so` for Necesse

Status: **queued** (after the first Steam Frame session; see
`doc/plans/steamframe.md`). This note captures the approach so it is not lost.

## 1. Why this is needed

Steamworks on Linux needs **two** libraries:

| Library | Origin | ARM64 (`linuxarm64`) status |
| --- | --- | --- |
| `libsteam_api.so` | Valve, Steamworks SDK | **Released** since SDK 1.63; 1.64 has exact interface parity with Necesse's x86 copy. On the Frame, Factorio's ARM64 build ships an AArch64 copy. |
| `libsteamworks4j.so` | `code-disaster/steamworks4j` (MIT), the JNI wrapper | **No published binary.** Upstream merged an ARM64 build script (`build-natives/build-linux-arm64.{sh,lua}`, commit `0161e4a`, 2026-11-01; draft PR #151 closed in its favour) but the repo resources and the Maven 1.10.0 artifact are x86-64 only, and the changelog only mentions the macOS fat dylib. |

The depot (`steamapps/common/Necesse/lib/steamworks4j-1.10.2-FAIR.jar`) is a
**private Fair Games build**, not upstream: 369 `Java_*` exports vs upstream
1.10.0's 351, with 18 FAIR-only functions:

```text
SteamAppsNative_createCallback
SteamControllerNative_activateActionSetLayer / deactivateActionSetLayer /
  deactivateAllActionSetLayers / getActiveActionSetLayers
SteamNetworkingMessagesNative_acceptSessionWithUser / closeChannelWithUser /
  closeSessionWithUser / createCallback / receiveMessagesOnChannel /
  releaseMessage / sendMessageToUser
SteamNetworkingUtilsNative_createCallback / enableDebugOutputHook
SteamUserStatsNative_getAchievementAndUnlockTime
SteamUtilsNative_showGamepadTextInput / getEnteredGamepadTextLength /
  getEnteredGamepadTextInput
```

`Necesse.jar` references `SteamNetworkingMessages` (multiplayer), the action-set
layer calls (Steam Input) and `getAchievementAndUnlockTime`, so a plain upstream
build would be missing entry points the game can reach.

While the real pair is being built, `steam-stub/` + `nativizer --steam-stub`
provide a no-op JNI so the game can be run and measured visually. It is a
development/demo tool, not a Steam implementation, and does not replace this
plan.

## 2. Build steps

1. **Toolchain**: devcontainer already has `g++-aarch64-linux-gnu`; add
   `premake5` (upstream scripts use it) or translate the build to a plain
   `aarch64-linux-gnu-g++ -shared` invocation. Upstream expects the repo layout
   `steamworks4j/{java-wrapper,jnigen,loader,server}` with `sdk/` beside it.
2. **SDK**: Valve's Steamworks SDK (partner download) or the public CI mirror
   used in `doc/plans/steamworks-arm64-recon.md` (`SteamworksSDK-v1.6x_arm64`
   payload). Need `public/steam/*.h` and `redistributable_bin/linuxarm64/`.
   Pin **SDK 1.64** (interface versions match the game; 1.63 also exports the
   14 symbols the JNI imports).
3. **Build upstream ARM64**:
   ```bash
   # inside a checkout of code-disaster/steamworks4j with sdk/ in place
   ./build-natives/build-linux-arm64.sh     # premake5 + make, aarch64
   # emits libsteamworks4j-arm64.so
   ```
4. **Port the 18 FAIR functions** into the upstream sources (they are thin
   wrappers over the Steamworks headers):
   * `SteamNetworkingMessages` — new callback class + 7 functions, follows the
     existing `SteamNetworkingSockets` pattern;
   * `SteamController` action-set layers — 4 calls on `SteamInput()` handles;
   * `SteamUserStats::GetAchievementAndUnlockTime`;
   * `SteamUtils` gamepad text input trio (`ShowGamepadTextInput`,
     `GetEnteredGamepadTextLength`, `GetEnteredGamepadTextInput`);
   * `SteamApps` callback + `SteamNetworkingUtils` callback/debug hook.
5. **Rename/copy for the loader**: the game's `GameSteamLibraryLoader` asks
   LWJGL for `steamworks4j` and `steam_api` (unsuffixed). Ship
   `libsteamworks4j.so` + `libsteam_api.so` (both AArch64) and stage them via
   `NATIVIZER_STEAMWORKS_LIB` (already copied into both the LWJGL extraction
   dir and the LibGDX/LWJGL override dirs).
6. **Verify**:
   ```bash
   nm -D --defined-only libsteamworks4j.so | grep -c '^.*Java_'   # >= 369
   comm -23 <(cut -d' ' -f3 recon.txt | sort) <(nm -D ... | ...)   # empty
   readelf -d libsteamworks4j.so | grep NEEDED                     # libsteam_api.so
   ```
   then on the Frame: `NATIVIZER_STEAMWORKS_LIB=<dir> just target-game 1169040`
   and confirm `SteamAPI.init=true` instead of the `UnsatisfiedLinkError`
   fallback.

## 3. Licensing / distribution

`libsteamworks4j.so` is our build of MIT code (safe to ship). Valve's
`libsteam_api.so` is not open source: the SDK grants redistribution only as
part of a Steamworks game. Options, in order of preference:

1. build/run against a **user-provided SDK** (`NATIVIZER_STEAMWORKS_LIB` points
   at it), never committing its binaries;
2. for local validation only, use the AArch64 `libsteam_api.so` from an
   installed ARM64 Steam game on the device (Factorio has one) — never
   redistribute it;
3. ask Armada OS to ship the SDK pair system-wide (they already ship ARM64
   Steam), and have nativizer consume it.

## 4. Open questions

* Does upstream master already contain the newer interfaces (the 404 on
  `SteamNetworkingMessagesNative.java` says no), or is the FAIR build based on
  a private branch? Porting is the safe route either way.
* JNI ABI drift: the 18 functions must match FAIR's `*Native` method signatures
  exactly (the jar's classes are the contract). Extract them with `javap -p`
  from the FAIR jar before writing C++.
* Steam Input action-set layers on the Frame talk to Steam's own Input API; a
  first native boot only needs the symbols to exist, not to work perfectly.
