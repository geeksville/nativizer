---
name: reverse-engineering
description: Recover the behavior of a stripped native or JNI library shipped with a game/app so it can be reimplemented (or faithfully stubbed) for another architecture. Use when the vendor binary has no source, no public ARM64 build, or a private fork must be matched.
---

# Reverse-engineering a shipped native / JNI library

Use this when a game ships a private native library (often inside a jar) and we
must reimplement its behavior for ARM64, or extend a stub until it is faithful.
Worked example in this repo: `steamworks4j-build/fair-compat.cpp` for the FAIR
`libsteamworks4j.so` (see `doc/plans/steamworks4j.md`).

## Rules

* Only analyze binaries you are allowed to use. Do not commit vendor
  binaries, extracted code, or keys; keep them under `artifacts/` (git-ignored).
* Treat the binary as the specification of **behavior**, not as code to copy.
  Reimplement in our own source; prefer official headers/helpers over
  reproducing raw struct writes.
* Never replicate a buffer overflow or unchecked length just because the
  vendor binary has one. Be safe where behavior is unobservable.
* Record the artifact hash, version and the exact symbol list you diffed, so
  the result is reproducible after a game update.

## Tools (devcontainer)

`radare2` (in `.devcontainer/Dockerfile`), `binutils` (`objdump`, `nm`,
`readelf`, `strings`, `c++filt`), `gdb`, `file`, `unzip`, plus the JDK
(`javap`). For Java-side contracts, `javap -p -c -classpath game.jar Class`.
Helper: `scripts/disas.sh <library> <symbol>` (r2 `pdf` of one function). For
arm64 Mach-O/fat binaries (huge `LC_SYMTAB` read by offset, arm64 slice
extraction, `capstone` disassembly) use the recipes in
`.clinerules/skills/mac-on-arm-linux/` section 3; its `/tmp/venv` is tmpfs and
must be recreated after a container restart.

## Workflow

1. **Pin the artifact.** Note where it came from (jar entry, depot path),
   size and SHA-256. Copy it to `artifacts/` and never edit the original.
2. **Inventory.** `file`, `readelf -h -d` (arch, NEEDED, SONAME), `nm -D
   --defined-only` (exports), `strings -n 6` (Java class/method names,
   interface versions, error messages). Stripped libraries often keep
   **dynamic RTTI and C++ symbols** (`_ZTV…`, `typeinfo for …`) — check
   `.dynstr` first, it can hand you class names for free.
3. **Recover the contract from the caller.** For JNI, `javap -p -c` on the
   game's Java classes gives class names, native method signatures, field
   names and how results are used. Public third-party sources (e.g. upstream
   steamworks4j) often provide the surrounding API and coding patterns.
4. **List the target symbols.** For a JNI replacement, the exact `Java_*`
   exports (including signature-mangled overload names) are the contract.
   Take the list from the binary (`nm -D | grep '^Java_'`), not from `javap`.
5. **Disassemble only what matters.**
   `r2 -q -e scr.color=0 -A -c 's sym.<name>; pdf' lib.so`
   (`scripts/disas.sh` does this). Use `objdump -d -M intel --disassemble=…`
   as a second opinion, and `is~`, `afl~` to find symbols. Save output to a
   file; annotate call targets.
6. **Decode the calls.**
   * PLT/`sym.imp.` names give the external API used (e.g.
     `SteamAPI_RegisterCallback`, `SetDebugOutputFunction`).
   * C++ virtual calls (`call qword [rax + N]`) are interface methods: match N
     against the vendor SDK header's method order.
   * JNI calls go through `(*env)->…` (`call qword [rax + N]`): divide the
     offset by 8 and look it up in the JNIEnv table (see reference below).
   * `lea rsi, str.…` before `FindClass`/`GetMethodID` gives Java class names
     and signatures; `strings` finds the same names without disassembly.
7. **Reconstruct C++ classes from RTTI.** Look for `SteamXCallback`, its
   `CCallback<Class, Event_t, false>` members and the callback IDs passed to
   `SteamAPI_RegisterCallback`; mirror the pattern used elsewhere in the
   upstream sources (`SteamCallbackAdapter` + `invokeCallback` +
   `callVoidMethod`).
8. **Check ABI details against the official headers.** Struct field offsets,
   handle widths (e.g. `InputHandle_t` is `uint64`), enum values, and whether
   an accessor macro's historical context name hides a newer interface
   (`SteamInput()` maps to a `SteamController_…` context on the Intel build).
9. **Implement behind a build script.** Keep the reconstruction in a separate
   source file (e.g. `fair-compat.cpp`), compiled with upstream sources; patch
   upstream signatures in a *copy* if the game's Java differs.
10. **Verify three ways.**
    * **Export parity**: `nm -D` set must equal the vendor set (fail the build
      otherwise).
    * **Targeted probe**: a small program that calls each reconstructed
      function against the real dependency (loopback for networking, real
      callbacks/hook toggles, free paths). Example:
      `probes/NetworkingProbe.java`.
    * **Regression**: run the real application; compare logs/behavior against
      the vendor path.

## JNIEnv call-table reference (jni.h order, JDK 8–21)

`call qword [rax + 0xNNN]` in a JNI function means `(*env)->Function(...)`;
**index = 0xNNN / 8**. Verified against `jni.h` (the struct has 4 reserved
pointer fields before `GetVersion`):

| Offset | Index | Function |
| --- | --- | --- |
| 0x030 | 6 | `FindClass` |
| 0x0e0 | 28 | `NewObject` |
| 0x0f0 | 30 | `NewObjectA` |
| 0x0f8 | 31 | `GetObjectClass` |
| 0x108 | 33 | `GetMethodID` |
| 0x538 | 167 | `NewStringUTF` |
| 0x548 | 169 | `GetStringUTFChars` |
| 0x550 | 170 | `ReleaseStringUTFChars` |
| 0x558 | 171 | `GetArrayLength` |
| 0x568 | 173 | `GetObjectArrayElement` |
| 0x570 | 174 | `SetObjectArrayElement` |
| 0x6f0 | 222 | `GetPrimitiveArrayCritical` |
| 0x6f8 | 223 | `ReleasePrimitiveArrayCritical` |
| 0x728 | 229 | `NewDirectByteBuffer` |
| 0x730 | 230 | `GetDirectBufferAddress` |
| 0x738 | 231 | `GetDirectBufferCapacity` |

Offsets 0x2xx–0x5xx are `Get<Type>Field`/`Call<Type>Method`; identify them from
the surrounding `GetFieldID`/`GetMethodID` string constants rather than
guessing. A variadic `env->NewObject(clazz, ctor, …)` often becomes a small
compiler thunk (e.g. `fcn.00025700`) that forwards to `NewObjectA`.

## Patterns and pitfalls

* **Overloaded natives** use signature-mangled names; take symbols from the
  binary. A plain `JNIEXPORT …` with the short name will not be found.
* **Return-value semantics matter**: the vendor may return `NULL` vs `""`,
  `false` vs `0`, or a raw `EResult`/enum int. Check the Java side's use.
* **Length semantics**: C-string buffer sizes often include the NUL. Match the
  vendor's interpretation (e.g. gamepad text input passes the Java `int`
  straight to `cchText`).
* **Use official helpers for ABI structs** (`SteamNetworkingIdentity::Clear()`
  / `SetSteamID64()`), not the vendor's partial stack writes.
* **Callbacks run on foreign threads**: use the upstream adapter's
  `invokeCallback`/`attach()` (AttachCurrentThread) or the same discipline.
* **Handles** may be wider than they look (`InputHandle_t` is `uint64`);
  check typedefs before casting.
* **Bugs**: do not reproduce overflows/unbounded writes; allocate safely.
* **Contexts**: interface accessor macros can have historical names
  (`SteamInput()` uses a `SteamController_…` context symbol). Trust the vtable
  order in the SDK header to identify the interface.

## Worked example (this repo)

`steamworks4j-build/fair-compat.cpp` replaces 18 private FAIR JNI functions:

* RTTI in the Intel lib exposed `SteamAppsCallback`,
  `SteamNetworkingMessagesCallback`, `SteamNetworkingUtilsCallback` and their
  `CCallback<…>` members.
* `Java_*` disassembly showed `SteamAPI_RegisterCallback` IDs, interface vtable
  slots (`ISteamNetworkingMessages002`, `ISteamNetworkingUtils004`), the Java
  constructor `(JLjava/nio/ByteBuffer;IIJ)V` for `SteamNetworkingMessage`,
  `NewDirectByteBuffer`/`SetObjectArrayElement`, and callback signatures
  `(I)V`, `(J)V`, `(ILjava/lang/String;)V`.
* Verification: 369/369 exports, `probes/NetworkingProbe.java` against real
  Steam (init, SteamID, debug hook, send→OK, receive 1 message, free, close),
  then a full game run with Workshop mods.

## Checklist

- [ ] Artifact hash/version recorded and copied to `artifacts/`.
- [ ] Exported-symbol set captured from the binary (and diffed in the build).
- [ ] Java/API contract listed for every target function.
- [ ] Each function disassembled; JNI table indices and external calls noted.
- [ ] Callback classes/RTTI mapped; thread attach handled.
- [ ] ABI details checked against official headers.
- [ ] Safe reimplementation (no vendor overflows), built for the target arch.
- [ ] Export parity + targeted probe + full-app regression passed.
- [ ] Findings and gaps documented in `doc/plans/`.
