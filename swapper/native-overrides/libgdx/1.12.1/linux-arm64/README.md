# LibGDX 1.12.1 Linux ARM64 natives

Space Haven (appid `979110`, build `23680735`) bundles these two LibGDX
`1.12.1` native libraries for Linux ARM64:

| File | SHA-256 |
| --- | --- |
| `libgdxarm64.so` | `9d7ca5063604a21b75ca4b32b8b5718e9eb2757f913e23b4dcfa669df63434e4` |
| `libgdx-freetypearm64.so` | `3e3c8082621e3a80748f279a4235885ec48da73ecb6d3960bc3d88a50f16fbd5` |

They are the matching ARM64 builds for the x86_64 names the game asks LWJGL
for (`gdx64`, `gdx-freetype64`); nativizer aliases them at swap time. LibGDX is
Apache-2.0 licensed; these are unmodified runtime libraries from the game's
`spacehaven.jar`, not game content.

`nativizer` also accepts an override directory through
`NATIVIZER_LIBGDX_LIBS`. Keep the original `libgdxarm64.so` /
`libgdx-freetypearm64.so` names; aliases are created automatically.
