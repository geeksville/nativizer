# patches/jvm — the extra things a bundled JDK asks the runtime for

Java games on Machlator bring their own JVM (Project Zomboid ships a Zulu 25 under
`Contents/PlugIns/jre-aarch64/`), and a JVM asks the host for things a game's engine never would.

| Patch | What it fixes |
| --- | --- |
| `fixes/0001-frameworks-the-CoreFoundation-locale-formatter-encodi.patch` | `java_props_macosx.c` sets the macOS system properties through CoreFoundation; with `_CFLocale*`, `_CFDateFormatter*`, `_CFNumberFormatter*`, `_CFCalendar*` and `_CFTimeZoneCopyLocalizedName` unbound, the JDK's `-D` values (its class path included) decode wrong and `System.loadLibrary("nio")` fails. Minimal answers added; `_kCFCoreFoundationVersionNumber`, `_CFTimeZoneCreateWithName` and `_SCDynamicStoreCopyProxies` are the runtime's own since 0.5.93 and are left to it |

**Dropped on the `8db20c3` (0.5.93) base (2026-12-24):** the former `0001` (strip `-XX:+UseZGC`
from a game's `JVMOptions` in its Info.plist) is obsolete — 0.5.93's
`runtime/engines/java/java_vm.cpp` turns ZGC off itself (`-XX:-UseZGC` in `_JAVA_OPTIONS`) when
the Java heap's 4 TiB base address cannot be mapped; the remaining patch was renumbered `0001`.

Applied **after** `patches/common/` by `tools/build-machlator.sh` (it relies on the `CFString`
work that went upstream via PR #83, formerly `patches/common/fixes/0004`–`0005`), so a dev build
is: upstream `main` → `patches/common` → `patches/jvm`.
