# LibGDX ARM64 natives — licensing

This directory holds the ARM64 LibGDX native libraries nativizer stages ahead
of a game's classpath. The two `.so` files under `1.12.1/linux-arm64/` are
committed (they are the unmodified runtime libraries bundled by Space Haven;
SHA-256s are in `1.12.1/linux-arm64/README.md`). `bin/fetch-payloads.sh`
downloads the equivalent Maven Central builds into
`swapper/payloads/libgdx/1.12.1/linux-<arch>/`.

| File / component | Version | License | Notes |
| --- | --- | --- | --- |
| `libgdxarm64.so` — LibGDX core | 1.12.1 | **Apache License 2.0** | Copyright 2011 See AUTHORS file. Source and full `LICENSE` at <https://github.com/libgdx/libgdx>. |
| `libgdx-freetypearm64.so` — LibGDX FreeType extension | 1.12.1 | **Apache License 2.0** (the binding) | The JNI binding is Apache-2.0 (see the `FreeType.java` header). |
| FreeType, statically linked into `libgdx-freetypearm64.so` | bundled by LibGDX | **FreeType Project License (FTL)**, or **GPLv2 or later** | Copyright 1996-2002, 2006 David Turner, Robert Wilhelm, Werner Lemberg. FreeType is dual-licensed; choose one. Binary redistribution of the FTL option must state that the software is based in part on the work of the FreeType Team. See <https://freetype.org/license.html> (`docs/FTL.TXT`, `LICENSE.TXT`). |

Apache-2.0 obligations: keep the copyright and license notices with any
redistribution, and mark modified files. The libraries here are unmodified
upstream builds.

These are runtime libraries, not game content. This summary is not legal
advice; the upstream license files are authoritative.
