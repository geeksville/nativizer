# Steamworks ARM64 Recon (2026-12-12)

**Scope.** Verify Valve's new ARM/ARM64 Steamworks support, determine what it means
for *Necesse* and `nativizer`, and update the plans. This is a documentation/ABI
recon, not an on-device test.

**Method.** Read Valve's Steamworks announcements and Steam Frame documentation;
inspect the published `linuxarm64` SDK payload (via public mirrors, because the
official SDK download requires a partner login); compare its ABI against the
shipped Necesse `steamworks4j-1.10.2-FAIR` natives; inspect Armada OS's Steam
bootstrap and packaging.

## 1. TL;DR

* **Steamworks SDK 1.63 (2025-11-19) officially added `linuxarm64` and
  `androidarm64` libraries.** The release note's General section says exactly:
  “Added libs for linuxarm64 and androidarm64.”
* SDK **1.64** (2026-03-11) changed `linuxarm64` to use **4 KB max page size**
  (from 64 KB), changed `androidarm64` to 16 KB pages and static libc++, and is
  the best interface match for the installed Necesse build.
* SDK **1.65** (2026-07-24, re-released Jul 27/31) adds Steam Machine/Steam
  Frame/Steam Deck hardware APIs (`IsRunningOnSteamHardware`,
  `GetSteamHardwareDefaultConfig`, `IsRunningUnderProton`) and Steam Frame
  Controller input origins.
* **Steam Frame is a standalone ARM64 SteamOS device.** Valve's docs say:
  “Supported execution models include Windows and Linux PC titles as well as
  native ARM64 and Android-based APKs.” Its dev upload flow offers
  **Android**, **Steam Linux Runtime 3.0 ARM64 (Sniper)** for Linux ARM64
  binaries, and **Steam Play (Proton)** for Windows.
* The ARM64 `libsteam_api.so` is real and usable: AArch64 ELF, glibc,
  SONAME `libsteam_api.so`, and **SDK 1.64's ARM64 interface versions exactly
  match the x86 `libsteam_api.so` bundled in Necesse's FAIR jar**.
* The game's existing `libsteamworks4j.so` needs only **14** `libsteam_api`
  symbols; the ARM64 1.63/1.64/1.65 libraries export **all 14**.
* **Armada OS already ships an ARM64 Steam client** (“ARM64 Steam with FEX
  translation and Proton compatibility”), including `bins_sdk_linuxarm64` and a
  `~/.steam/sdkarm64 -> .../Steam/linuxarm64` symlink. That is the environment
  an ARM64 `libsteam_api.so` expects.
* **Consequence:** the “no ARM64 Steamworks” blocker is gone for current
  Armada / Steam Frame-style environments. The v0.1 plan should use Valve's
  official ARM64 `libsteam_api.so` (pin **SDK 1.64**) instead of a stub. The
  stub/proxy remains useful only as fallback for environments where Steam is
  still x86-only, and as fault injection.
* **Still true:** Necesse has no offline mode, so the ARM64 Steamworks layer
  must initialize successfully. The custom FAIR `libsteamworks4j.so` still has
  to be rebuilt for `aarch64` and its 369 exports verified. On-device testing
  remains mandatory.

## 2. Release timeline

| Date (UTC) | Version | Relevant notes |
| --- | --- | --- |
| 2025-11-19 00:45 | **Steamworks SDK 1.63** | General: “Added libs for linuxarm64 and androidarm64.” `ISteamMusicRemote` removed; Lenovo Legion Go and generic-controller action origins. |
| 2026-03-11 21:51 | **Steamworks SDK 1.64** | “linuxarm64 libs now use 4KB max page size (from 64KB).” “androidarm64 libs now statically link libc++” and use 16 KB max page size. |
| 2026-07-24 01:22 | **Steamworks SDK 1.65** | New Steam Machine / Steam Frame / Steam Deck section; `IsRunningOnSteamHardware()` and `GetSteamHardwareDefaultConfig()`; `IsRunningUnderProton()`; Steam Frame Controller action origins; UGC/Remote Play additions. Re-released 2026-07-27 and 2026-07-31. |

The 1.63 notes do **not** explicitly mention Steam Frame. The Steam Frame
connection is supported by timing and by Valve's own Steam Frame docs (native
ARM64 runtime) and the 1.65 notes, but treat “1.63 exists because of Steam
Frame” as an inference, not a quoted fact.

## 3. What Steam Frame officially supports

From `partner.steamgames.com/doc/steamhardware/steamframe` (accessed 2026-12-12):

> Steam Frame is a standalone virtual reality headset designed primarily for
> low-latency streaming of player's Steam Library from a PC, while also
> supporting standalone experiences for both VR and Non-VR. [...] running
> SteamOS. [...] Supported execution models include Windows and Linux PC titles
> as well as **native ARM64** and Android-based APKs.

From the “How to load and run games on Steam Frame” page, the upload runtime
choices are:

* **Android** for an APK.
* **Steam Linux Runtime 3.0 ARM64 (Sniper)** for a Linux ARM64 binary.
* **Steam Play (Proton)** for a Windows executable.

The Steam Frame Standalone Verified program and the 1.65 SDK additions
(`IsRunningOnSteamHardware`, hardware default config, Steam Frame Controller
origins) show Valve is treating native ARM64 SteamOS games as a first-class
target, not only as streamed or emulated content.

## 4. SDK payload: what `linuxarm64` actually contains

The official SDK zip requires a Steamworks partner login. Public CI mirrors of
the SDK confirm the layout and let us inspect the binaries:

```text
redistributable_bin/linuxarm64/libsteam_api.so
public/steam/lib/linuxarm64/libsdkencryptedappticket.so
tools/ContentBuilder/builder_linuxarm64/linuxarm64/steamcmd
tools/ContentBuilder/builder_linuxarm64/linuxarm64/steamerrorreporter
tools/ContentBuilder/builder_linuxarm64/linuxarm64/crashhandler.so
```

Android equivalents (`redistributable_bin/androidarm64/libsteam_api.so`) also
exist. The CMake-friendly ARM64 archive contains
`lib/steam/libsteam_api.so`, `include/steam/*.h`, etc.

### 4.1 ARM64 `libsteam_api.so` versions

| SDK | Size | SHA-256 | BuildID | Dynamic exports | Interface delta vs. Necesse's x86 lib |
| --- | ---: | --- | --- | ---: | --- |
| 1.63 | 381,344 | `c841911dd0c99a277aff9048f20c73759d267ec45ce41381d7c8b44f5bdec1cf` | `b09313a1b829d29b7e308131847428c754e77adf` | 1,109 | `SteamApps008` / `RemotePlay003` instead of 009 / 004 |
| **1.64** | **381,904** | **`179bfb241de94c0320755b558d91edb0004f72d98bf7ad6f1147f9ada835dcbc`** | **`08cecd5b7e0eb610db35bdb7823783903fe3df94`** | **1,117** | **none — exact interface-version match** |
| 1.65 | 390,376 | `6010ff5049f0154a270092cb93729f1fc691d28e3b8a6f5fc6f8fcccfbd1e508` | `6a3b5042d0271533d9b3725e959801b2d40f51e4` | 1,130 | `Input007`, `NetworkingSockets013`, `Utils011`, `MatchMakingServers003` (game uses 006/012/010/002) |

All three are:

```text
ELF 64-bit LSB shared object, ARM aarch64
NEEDED  libdl.so.2, ld-linux-aarch64.so.1, libpthread.so.0, libc.so.6
SONAME  libsteam_api.so
```

They are glibc AArch64 libraries, which matches Armada (Fedora bootc, glibc)
and SteamOS ARM64. The ARM64 `steamcmd` in ContentBuilder is also a real
AArch64 ELF executable.

The 1.64 release is the sweet spot for Necesse: it has the 4 KB page-size fix
and its interface versions match the game's bundled x86 library **exactly**.
1.65's newer Input/Networking/Utils interfaces are probably backward-compatible
on the Steam client, but they are unnecessary risk for this title.

## 5. ABI check against Necesse's `steamworks4j-1.10.2-FAIR`

The game's JNI library is x86_64, but its `libsteam_api` dependency surface is
tiny. `nm -D --undefined-only` on the extracted
`libsteamworks4j.so` shows exactly 14 Steamworks symbols:

```text
SteamAPI_GetHSteamUser              SteamAPI_RegisterCallback
SteamAPI_RegisterCallResult         SteamAPI_ReleaseCurrentThreadMemory
SteamAPI_RestartAppIfNecessary      SteamAPI_RunCallbacks
SteamAPI_Shutdown                   SteamAPI_UnregisterCallback
SteamAPI_UnregisterCallResult       SteamInternal_ContextInit
SteamInternal_FindOrCreateGameServerInterface
SteamInternal_FindOrCreateUserInterface
SteamInternal_SteamAPI_Init
SteamAPI_IsSteamRunning
```

**All 14 are exported by the ARM64 1.63, 1.64 and 1.65 libraries** (verified with
`nm -D --defined-only`; missing count = 0 for each). The JNI bridge does not
directly link dozens of flat `SteamAPI_ISteam*` functions, which makes the ABI
match much easier than feared.

Interface-version parity (from the string tables):

| Interface | Necesse x86 | SDK 1.63 ARM64 | SDK 1.64 ARM64 | SDK 1.65 ARM64 |
| --- | --- | --- | --- | --- |
| SteamClient | 023 (and 017) | 023 | 023 | 023 |
| SteamUser | 023 | 023 | 023 | 023 |
| SteamApps | 009 | 008 | **009** | 009 |
| SteamUserStats | 013 | 013 | 013 | 013 |
| SteamUGC | 021 | 021 | 021 | 021 |
| SteamFriends | 018 | 018 | 018 | 018 |
| SteamInput | 006 | 006 | **006** | 007 |
| SteamNetworkingSockets | 012 | 012 | **012** | 013 |
| SteamNetworkingUtils | 004 | 004 | 004 | 004 |
| SteamUtils | 010 | 010 | **010** | 011 |
| SteamMatchmakingServers | 002 | 002 | **002** | 003 |
| SteamRemotePlay | 004 | 003 | **004** | 004 |

Recommendation: **pin `libsteam_api.so` from Steamworks SDK 1.64
(`linuxarm64`)** for the ARM64 runtime bundle. Rebuild `libsteamworks4j.so` for
`aarch64` from the steamworks4j 1.10.2 source plus the Fair patches, link it
against that library, and diff the result against the checked-in
`doc/plans/recon/steamworks4j-1.10.2-FAIR.x86_64.jni-symbols.txt` (369 symbols).

Because `libsteamworks4j.so` has `NEEDED libsteam_api.so`, the two files must be
in the same directory that `GameSteamLibraryLoader` exposes via
`org.lwjgl.librarypath` — the same extraction directory LWJGL uses. The clean
way to deliver them is a shadow classpath entry with an ARM64 steamworks4j jar
(same 1.10.2-FAIR classes, ARM64 natives at the jar root) ahead of the depot's
x86 jar, leaving the depot untouched.

## 6. Armada OS: ARM64 Steam client already exists

Armada's README (commit `b02c6be`, 2026-12-12) states:

> Armada brings Steam, FEX, Proton, and a full Linux desktop to supported ARM64
> gaming handhelds.
>
> - **ARM64 Steam with FEX translation and Proton compatibility**

Its Steam bootstrap is not an x86 Steam under FEX: it fetches Valve's ARM64
Steam client channel and packages the ARM64 SDK/runtime pieces:

```text
packages/steam-bootstrap/generate.sh:
  STEAM_ARM_CHANNEL="steamdeck_stable"
  STEAM_ARM_MANIFEST_NAME="steam_client_${STEAM_ARM_CHANNEL}_linuxarm64"
  ln -sfn ../.local/share/Steam/linuxarm64 "${DOT_STEAM}/sdkarm64"
  ln -sfn ../.local/share/Steam/steamrtarm64 "${DOT_STEAM}/binarm64"
```

The checked-in ARM64 Steam manifest (`packages/steam-bootstrap/manifests/1788652215`)
includes `bins_linuxarm64`, **`bins_sdk_linuxarm64`**, `runtime_scout_linuxarm64`,
`runtime_steamrt_linuxarm64`, `steam_linuxarm64`, and the ARM64 UI/codec/runtime
archives. `system_files/usr/lib/armada/armada_steam.py` repairs the same links:

```python
links = {"steam": "", "root": "", "sdk32": "linux32", "sdk64": "linux64",
         "sdkarm64": "linuxarm64", "binarm64": "steamrtarm64", ...}
```

That `~/.steam/sdkarm64 -> ~/.local/share/Steam/linuxarm64` link is exactly the
kind of path an ARM64 `libsteam_api.so` needs to find Valve's ARM64
`steamclient.so`. This strongly suggests the official ARM64 Steamworks library
will work on Armada without any stub or proxy.

Two cautions:

* FEX is still used for x86 games; the ARM64 runtime is a separate execution
  path. A native ARM64 Java game must be launched through the ARM64 Steam
  session/runtime, not through FEX.
* Confirm the actual `steamclient.so` path and Steamworks init on-device. The
  loader's exact path string should be verified with `strace`/`LD_DEBUG` or by
  running an ARM64 `SteamInitProbe`.

## 7. What this changes for nativizer / Necesse

### 7.1 Risk ranking

| Risk | Before this recon | After this recon |
| --- | --- | --- |
| ARM64 Steamworks library | **Blocker:** no Valve ARM64 `libsteam_api.so`; stub/proxy mandatory | **Solved for ARM64 Steam clients:** official SDK 1.63+ provides it; SDK 1.64 has exact interface parity |
| Steamworks init | Stub must fake success or game hangs | Real ARM64 Steamworks should initialize; no stub needed on Armada/Steam Frame-style systems |
| Steamworks JNI | Rebuild `libsteamworks4j.so` for aarch64 | Unchanged: rebuild + 369-symbol diff; 14-symbol `libsteam_api` ABI surface is easy |
| x86-only Steam environments | Same problem as before | Fallback only: stub/proxy still needed if Steam client lacks ARM64 `steamclient.so` |
| Graphics / performance | Unproven on Adreno | Unchanged: X11-only GLFW, Freedreno vs. Zink, soak tests, benchmark late game |

### 7.2 Plan changes

1. **Use Valve's official ARM64 `libsteam_api.so` (pin SDK 1.64).** Replace the
   “v0.1 ARM64 stub” as the primary Steamworks implementation with the real
   library. Keep the stub/proxy as fallback and fault injection.
2. **Rebuild `libsteamworks4j.so` for aarch64** from steamworks4j 1.10.2 plus
   the FAIR patches. Link against the SDK 1.64 ARM64 `libsteam_api.so`; verify
   all 369 JNI exports and the 14-symbol import surface.
3. **Ship the ARM64 pair as a shadow jar** (same classes, ARM64
   `libsteamworks4j.so` + `libsteam_api.so` at the jar root) ahead of the depot
   jar on the classpath, or prepopulate the LWJGL extraction directory. Do not
   write into `steamapps/common/Necesse`.
4. **Keep the no-offline requirement.** The game still calls
   `SteamAPI.init()` and hangs on failure; the watchdog is still needed for
   version mismatch, JNI/ABI errors and graphics crashes.
5. **Keep the proxy as a legacy/fallback path** for environments whose Steam
   client is still x86-only; it is no longer a v0.2 requirement for Armada.
6. **Add an ARM64 probe mode** that mirrors the real game: load the official
   ARM64 `libsteam_api` via the custom loader, assert `init=true`, read
   SteamID/AppBuildId, query stats/UGC, then run the same test through the real
   `Necesse.jar` classpath.
7. **Distribution/licensing:** Valve's Steamworks SDK redistributables are meant
   to ship with games, but do not commit the binary to git. Fetch/cache it in
   the runtime bundle and record its hash/BuildID; re-verify against the
   partner SDK after updates.

### 7.3 Test matrix

| Environment | Expected result |
| --- | --- |
| Armada OS (ARM64 Steam + Steam Linux Runtime ARM64) | Official ARM64 libsteam_api initializes; native Necesse boots |
| Steam Frame (native ARM64 runtime) | Same, once hardware/devkit is available |
| x86 Steam client under FEX (old/other distro) | ARM64 lib cannot load x86 `steamclient.so`; fallback/proxy path applies |
| Windows depot under Proton | Different launch path; current nativizer target is the Linux depot |

## 8. Open questions

1. **Exact loader path:** confirm ARM64 `libsteam_api.so` resolves
   `~/.steam/sdkarm64/steamclient.so` (or another path) on Armada. The Armada
   symlink and the x86 library's `.steam/sdk64` behaviour make `sdkarm64` the
   most likely path.
2. **Steam client interface support:** the game JNI requests SteamInput006,
   SteamNetworkingSockets012, etc. SDK 1.64's ARM64 library uses the same
   versions; verify Armada's current ARM64 Steam client still serves them.
3. **FAIR patches:** the custom 1.10.2-FAIR JNI may contain Fair-specific
   changes. Diff the 369 exports after rebuilding; a missing symbol means a
   patch was not reproduced.
4. **SDK version drift:** 1.65 advances four interfaces. If Necesse is updated
   to a newer steamworks4j/SDK, re-run the interface-parity check before
   bumping the runtime.
5. **Page size:** 1.64's 4 KB `linuxarm64` maximum is the safer choice; confirm
   the target kernel/glibc combination (Armada is 4 KB-tolerant, Steam Frame
   uses its own runtime).
6. **Steam Frame vs. Armada:** both are ARM64 SteamOS-like, but only Armada is
   available for testing now. Steam Frame-specific APIs/behaviour may differ.
7. **Redistribution:** confirm current Steamworks SDK redistribution terms for
   bundling `libsteam_api.so` in a third-party runtime cache (the game already
   ships an x86 copy).

## 9. Sources

* Valve announcement (SDK 1.63, 2025-11-19):
  `https://store.steampowered.com/news/group/4145017/view/627817201164877825`
* Valve announcement (SDK 1.64, 2026-03-11):
  `https://store.steampowered.com/news/group/4145017/view/520866849641988250`
* Valve announcement (SDK 1.65, 2026-07-24; re-released Jul 27/31):
  `https://store.steampowered.com/news/group/4145017/view/678504885369439020`
* Steamworks SDK documentation:
  `https://partner.steamgames.com/doc/sdk`
* Steam Frame documentation:
  `https://partner.steamgames.com/doc/steamhardware/steamframe`
* Steam Frame “How to load and run games”:
  `https://partner.steamgames.com/doc/steamhardware/steamframe/loadgames`
* Steam Hardware/Proton documentation:
  `https://partner.steamgames.com/doc/steamhardware/proton`
* Public SDK CI mirror used for payload inspection:
  `https://github.com/julianxhokaxhiu/SteamworksSDKCI/releases/tag/1.63`,
  `.../1.64`, `.../1.65`
* Public SDK tree mirror:
  `https://github.com/rlabrecque/SteamworksSDK`
* Armada OS README / bootstrap / Steam packaging (commit `b02c6be`):
  `https://github.com/armada-os/armada`
  `https://github.com/armada-os/armada/blob/main/packages/steam-bootstrap/generate.sh`
  `https://github.com/armada-os/armada/blob/main/system_files/usr/lib/armada/armada_steam.py`
  `https://github.com/armada-os/armada/blob/main/packages/steam-bootstrap/manifests/1788652215`

> Mirror caveat: Valve's official SDK download is partner-authenticated. The
> file-level facts above were checked against public mirrors of the SDK
> archives and the official release notes; use the partner-authenticated SDK
> for the actual build.

## 10. Reproduction commands

```bash
# Steamworks SDK 1.63 announcement body (store page is JS-rendered; fetch raw HTML)
curl -sL 'https://store.steampowered.com/news/group/4145017/view/627817201164877825?l=english' \
  -o /tmp/sdk163.html
python3 - <<'PY'
import html,re,json
s=html.unescape(open('/tmp/sdk163.html').read())
m=re.search(r'"body":"((?:[^"\\]|\\.)*)"',s)
print(json.loads('"'+m.group(1)+'"'))
PY

# Inspect ARM64 SDK payload (public CI mirror)
mkdir -p /tmp/sdk165 && cd /tmp/sdk165
curl -sL -o arm64.zip \
  'https://github.com/julianxhokaxhiu/SteamworksSDKCI/releases/download/1.65/SteamworksSDK-v1.65.0_arm64.zip'
unzip -o arm64.zip -d extract
file extract/lib/steam/libsteam_api.so
readelf -d extract/lib/steam/libsteam_api.so | grep -E 'NEEDED|SONAME'
nm -D --defined-only extract/lib/steam/libsteam_api.so | wc -l

# Compare the 14 symbols needed by the game JNI
G=~/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/Necesse
unzip -o -q "$G/lib/steamworks4j-1.10.2-FAIR.jar" libsteamworks4j.so libsteam_api.so -d /tmp/sw2
nm -D --undefined-only /tmp/sw2/libsteamworks4j.so | grep -E 'Steam(API|Internal)'
nm -D --defined-only extract/lib/steam/libsteam_api.so | sed 's/.* [A-Z] //' | sort -u > /tmp/arm64-exports
comm -23 <(nm -D --undefined-only /tmp/sw2/libsteamworks4j.so | sed 's/.* U //' | grep -E '^Steam(API|Internal)' | sort -u) \
         /tmp/arm64-exports
```

The exact ARM64 hashes/BuildIDs and interface differences are recorded in
`doc/plans/recon/steamworks-sdk-linuxarm64.txt`.

## 6. Update 2026-12-12 (Steam Frame session): who ships what

Everything above about the **SDK** still holds: Valve's `linuxarm64`
`libsteam_api.so` exists (1.63+) and is what the game imports. On the Frame a
real ARM64 build is installed — `steamapps/common/Factorio/bin/arm64/libsteam_api.so`
is `AArch64` — so the Valve half is available on-device and in the SDK.

The **JNI** half is not Valve's:

* `libsteamworks4j.so` is built by `code-disaster/steamworks4j` (MIT), not
  Valve. Valve has never shipped a JNI wrapper.
* Upstream merged an ARM64 build script on 2026-11-01
  (`build-natives/build-linux-arm64.sh` + `.lua`, commit `0161e4a`; draft PR
  `#151` was closed in its favour). It links
  `sdk/redistributable_bin/linuxarm64/libsteam_api.so` and would emit
  `libsteamworks4j-arm64.so`.
* **No ARM64 binary is published**: `java-wrapper/src/main/resources/` has only
  the x86-64 `.so`, `sw4j-1.10.0.jar` on Maven Central (2025-12-10) still
  contains an x86-64 `libsteamworks4j.so`, and `CHANGES.md` only lists the
  macOS fat dylib for 1.10.0. The GitHub releases page is empty.

FAIR is a private superset, measured against the locally cached jar:

```text
libsteamworks4j.so (FAIR 1.10.2): 369 Java_* exports
libsteamworks4j.so (upstream 1.10.0): 351 Java_* exports
FAIR-only: 18   upstream-only: 0
```

The 18 FAIR-only entry points are:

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
layer calls (Steam Input) and `getAchievementAndUnlockTime`, so an unmodified
upstream build is not sufficient. **Done** (see `doc/plans/steamworks4j.md`):
upstream's sources are built for ARM64 against SDK 1.64 `linuxarm64`, the 18
functions are reconstructed from the Intel FAIR JNI's disassembly and added in
`steamworks4j-build/fair-compat.cpp`, and the export set is diffed against
`doc/plans/recon/steamworks4j-1.10.2-FAIR.x86_64.jni-symbols.txt` (369/369).



