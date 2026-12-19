# patches/jvm — the extra things a bundled JDK asks the runtime for

Java games on Machlator bring their own JVM (Project Zomboid ships a Zulu 25 under
`Contents/PlugIns/jre-aarch64/`), and a JVM asks the host for things a game's engine never would. These two
are what its boot needs; both were found on 2026-12-18 while bringing Project Zomboid (appid 108600) up.

| Patch | What it fixes |
| --- | --- |
| `fixes/0001-foundation-drop-the-unsupported-XX-UseZGC-from-JVMOpti.patch` | A plist that asks for ZGC (`-XX:+UseZGC` in `JVMOptions`) makes HotSpot multi-map its heap with `mach_vm_remap(..., copy=FALSE)`, which a Linux host cannot do for private anonymous memory. The JVM then dies during VM init — a fault ~60 MB into the compressed-oops heap base (`x5 = 0x100000000`), before it prints anything. The option is dropped, logged |
| `fixes/0002-frameworks-the-CoreFoundation-locale-formatter-encodi.patch` | `java_props_macosx.c` sets the macOS system properties through CoreFoundation; with `_CFLocale*`, `_CFDateFormatter*`, `_CFNumberFormatter*`, `_CFCalendar*`, `_CFTimeZone*`, `_kCFCoreFoundationVersionNumber` and `_SCDynamicStoreCopyProxies` unbound, the JDK's `-D` values (its class path included) decode wrong and `System.loadLibrary("nio")` fails |

Applied **after** `patches/common/` by `tools/build-machlator.sh` (both rely on the `CFString` work that
went upstream via PR #83, formerly `patches/common/fixes/0004`–`0005`), so a dev build is:
upstream `main` → `patches/common` → `patches/jvm`.
