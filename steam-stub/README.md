# steam-stub — a fake Steamworks JNI for development runs

`nativizer --steam-stub` replaces the game's `steamworks4j` JNI with an ARM64
(or x86_64) **no-op stub** so a Java game that insists on Steamworks can start
without it. It exists to look at/inspect the native runtime before the real
ARM64 Steamworks pair is available, and for UI/rendering work that does not need
Steam features.

It is **not** a Steam implementation. There are no achievements, no Workshop
items, no friends, no networking, no overlay, and the SteamID is synthetic.
Games will log failed stat stores and behave as "offline" in every Steam sense.

## How it works

* `symbols.txt` lists the 369 `Java_*` JNI symbols exported by the
  `steamworks4j-1.10.2-FAIR` build that ships with Necesse. The list is derived
  from the x86-64 `libsteamworks4j.so` (`nm -D --defined-only`); JNI symbol
  names are API identifiers, not game content.
* `build.sh` generates one `JNIEXPORT jlong` no-op per symbol (a `jlong` return
  is ABI-correct for every `boolean`/`int`/`long`/pointer native here), with a
  small override table that makes the startup checks pass:
  `nativeInit` → `InitResult.OK`, `isSteamRunning`/`isSubscribed` → true,
  app id/build id, a synthetic SteamID, language and persona strings.
* A do-nothing `libsteam_api.so` is produced too: the game's loader asks LWJGL
  for `steam_api` by name and only needs the file to exist.

## Build

```bash
steam-stub/build.sh              # aarch64 + x86_64
steam-stub/build.sh aarch64      # one arch
```

Needs a compiler per target (`aarch64-linux-gnu-gcc` for the handhelds) and the
JDK headers. The output lands in `swapper/native-overrides/steam-stub/<arch>/`
(git-ignored); publish it into the user data dir with
`bin/install-native-overrides.sh`, or copy it to the target.

## Use

```bash
nativizer --steam-stub --measure <game command>     # wrapper mode
nativizer run --steam-stub -- <game command>        # explicit run mode
NATIVIZER_STEAM_STUB=1 nativizer ...                # environment equivalent
```

nativizer looks for the payload (arch-specific directory) in:

1. `NATIVIZER_STEAM_STUB_DIR` (explicit directory with the `.so` files),
2. `~/.local/share/nativizer/native-overrides/steam-stub/<arch>`,
3. the binary's `native-overrides/steam-stub/<arch>` (installed layouts),
4. `swapper/native-overrides/steam-stub/<arch>` in the repo (build output).

It stages the pair exactly like `NATIVIZER_STEAMWORKS_LIB`: into the LWJGL
extraction directory and into the staged native-override directory that is put
on `org.lwjgl.librarypath`/`java.library.path`, so it also works for LibGDX
games. A missing payload is a clean fallback (`steam-stub-missing`), not a
crash.

`NATIVIZER_STEAMWORKS_LIB` still takes precedence when both are set (useful for
A/B testing a real pair against the stub).

## When this becomes obsolete

As soon as the real ARM64 `libsteamworks4j.so` + Valve's `linuxarm64`
`libsteam_api.so` exist (see `doc/plans/steamworks4j.md`), the product path uses
those. The stub remains useful for:

* visual/UI/rendering work with no Steam client running,
* CI runs of the reproducer without a logged-in Steam account,
* deliberately testing "Steam missing" behaviour of the fallback logic.
