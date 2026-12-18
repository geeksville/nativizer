# patches/common — general Darwin & Foundation fixes for Machlator

Standalone, game-agnostic fixes on top of upstream Machlator (`5de3795`, upstream
`main`), applied by `tools/build-machlator.sh` alongside `patches/nms/` and
`patches/lensisland/`. Every patch here is independent of any specific game and
ready to be upstreamed to `K1rAQu/Machlator`. (The dev build's base is that same
commit plus open PR [#71](https://github.com/K1rAQu/Machlator/pull/71), the Vela
FSR 4 upscaler; these patches apply on either.)

| Patch | What it fixes |
| --- | --- |
| `fixes/0001-darwin-implement-dladdr-from-the-guest-image-range-t.patch` | Implement `darwin_dladdr()` from `DyldRuntime::find_image_for_address()` (with host `dladdr()` fallback) instead of returning 0, so self-locating dylibs/plugins/launchers get a real `dli_fname` and `dli_fbase` |
| `fixes/0002-darwin-register-___clear_cache-alongside-sys_icache_.patch` | Register `___clear_cache(begin, end)` (the compiler-rt/libSystem builtin clang lowers `__builtin___clear_cache` to) next to `_sys_icache_invalidate`, so guest JITs calling it flush the arm64 icache |
| `fixes/0003-darwin-track-non-RWX-MAP_JIT-reservations-so-JIT-fau.patch` | Record non-RWX `MAP_JIT` reservations (e.g. `PROT_NONE` code-cache reserves later committed via `mprotect(..., RWX)`) in `g_jit_regions` so `darwin_mprotect()` recognizes them as `MAP_JIT` and `guest_fault_dispatch()` forwards faults in committed JIT code to the guest's `SA_SIGINFO` handler (marking only committed ranges `rwx_active` so W^X toggle mode never unguards `PROT_NONE` pages) |
| `fixes/0004-frameworks-implement-CFStringCreateMutable-CFStringA.patch` | Implement `CFStringCreateMutable`, `CFStringAppendCString` (including Latin-1→UTF-8 conversion), and `CFStringNormalize` on top of Machlator's existing `NSMutableString`/`CFStringObj` backing |
| `fixes/0005-frameworks-honour-requested-encoding-in-CFStringGetC.patch` | Honour the requested `CFStringEncoding` in `CFStringGetCStringPtr` (returning `NULL` when not stored in that encoding, per `CFString.h`) and `CFStringGetCString` (encoding UTF-16LE/BE and Latin-1 accurately instead of returning raw UTF-8 bytes) |
| `fixes/0006-foundation-parse-top-level-string-array-values-in-Co.patch` | Parse top-level `<key>/<array><string>…</string></array>` entries in `Contents/Info.plist` and expose them as retaining `CFArray`s in both `objectForInfoDictionaryKey:`/`CFBundleGetValueForInfoDictionaryKey` and `infoDictionary` |
| `fixes/0007-frameworks-implement-NSBlockOperation.patch` | Register `NSBlockOperation` (`+blockOperationWithBlock:`, `-start`, `-main`, `-cancel`, `-isFinished`, `-isExecuting`, `-isCancelled`) with block copy + destructor cleanup |
