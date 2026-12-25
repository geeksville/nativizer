# `fex-cpu-probe` — differential CPU/JIT conformance probe

Answers one question with no game, no window, no clicks and no user: **does FEX
mis-emulate the x86-64 that HotSpot generates?** It runs a single `.class` file
twice — once in the guest x86-64 JVM through Proton/FEX, once in a native JVM —
and compares per-section checksums of *architectural results*.

Code generation is deliberately *not* compared: the JVM specification pins the
results (integer/long arithmetic is exact, `hashCode`, `Arrays.sort`,
`TreeMap`/`LinkedHashMap` order, `CRC32`, SHA-256/MD5, AES, `System.arraycopy`,
`AtomicLong`/`synchronized` totals and exception paths are fully specified, and
Java 17 mandates strict IEEE-754 per JEP 306, so `+ - * /`, `sqrt`, `fma`,
`rint`, `abs` are bit-exact). If FEX emulates x86-64 faithfully the two outputs
are identical; any difference is silent mis-emulation, and the differing
`SECTION` line localises it.

Transcendentals (`sin/cos/tan/pow/exp/atan2/cbrt/log1p`) come from each platform's
libm via `Math`/`StrictMath`, so they are printed on an `ADVISORY` line that is
**excluded** from the compared `TOTAL`.

## Sections (13 compared)

`int_alu`, `long_alu` (rotates, `multiplyHigh`, `divideUnsigned`),
`double_math`/`float_math` (`sqrt`, `fma`, `copySign`, `rint/floor/ceil/min/max`,
`nextUp`), `string_ops` (builder, `hashCode`, `substring`, `format`, string
switch, UTF-8 length), `array_ops` (`System.arraycopy`, TimSort,
`binarySearch`, `copyOf`, `String.join`), `branch_switch`, `poly_calls`
(interface dispatch + `instanceof` patterns), `collections` (LinkedHashMap /
TreeMap / ArrayList + streams), `crypto` (CRC32, SHA-256, MD5, AES/CBC — hits
the SHA-NI/AES-NI intrinsics), `threads_atomics` (8×200k with `AtomicLong` and
`synchronized`), `gc_churn`, `exceptions`.

## Result (2026-12-15, Odin 3 / armada-proton `-7`)

| run | JVM | TOTAL |
| --- | --- | --- |
| native (no emulation) | Temurin 17.0.21.1 x86-64 | `98ef1ad220231b6a` |
| **guest through FEX/wine+arm64ec** | depot **Oracle JDK 17.0.2 x86-64** | **`98ef1ad220231b6a`** |
| guest, `-XX:TieredStopAtLevel=1` | same | `98ef1ad220231b6a` |

Identical to the last digit, advisory libm included — so these idioms are *not*
where Eden Crafters breaks. See `docs/plans/eden-fex-crash.md` §14 in the `armada-tools` repo.

## Running it

```bash
# 1. build (host has no JDK; use the devcontainer image)
podman run --rm --userns=keep-id \
  -v "$PWD/probes/fex-cpu-probe:/w:z" -w /w \
  localhost/vsc-nativizer-<hash>:latest \
  bash -lc 'javac --release 17 -d out CpuProbe.java HelloProbe.java'

# 2. reference on a native x86-64 JVM (writes ref-x86-64.txt)
java -cp out -Dprobe.out=ref-x86-64.txt CpuProbe

# 3. deploy to the device and run the matrix (guest under FEX, file output)
rsync -a out/ armada@odin3:eden-diag/probe/
rsync -a probe-guest.sh probe-matrix.sh armada@odin3:nativizer/   # chmod +x afterwards
ssh armada@odin3 'cd ~/nativizer && setsid nohup ./probe-matrix.sh >/tmp/m.log 2>&1 </dev/null &'
ssh armada@odin3 'cat ~/eden-diag/matrix/summary.txt'
```

### Two operational gotchas worth remembering

* **The guest's stdout/stderr are unreachable.** Proton/wine plumbing swallows
  them (even `java.exe -version` yields zero bytes while exiting rc=0), so the
  probe appends every line to `-Dprobe.out=Z:/…/file.txt` instead — a real file
  on the Linux side. Writing per line means a crash still leaves the earlier
  sections.
* **`rsync -a` resets the exec bit** on scripts edited from the repo, and
  `setsid nohup ./script.sh` then fails with `Permission denied` *after* the ssh
  command has already returned success. `chmod +x` after every deploy.

Files: `probe-guest.sh` (stock Steam chain with `jre/bin/java.exe` substituted
for `EdenCrafters.exe`), `probe-matrix.sh` (the variant matrix),
`eden-fex-debug.sh` (the real game launch capture, for reference),
`ref-x86-64.txt` (the native reference output).
