# nativizer launcher

Rust, std-only, single binary. Scope: the fingerprinter plus the launcher and
measurement — the thing that a Steam launch option calls as
`nativizer %command%`. It is profile/inspection-driven: appid (Steam env or
`--appid`), JRE, jars, Packr `config.json`, LWJGL natives.

```bash
cargo fmt --check
cargo clippy --all-targets
cargo test                    # 41 unit tests
cargo build --release

# inspect any app (Necesse by default; --appid selects another)
cargo run -- fingerprint --appid 1169040
cargo run -- fingerprint --appid 1279600

# wrapper mode: observation + measurement on x86_64, ARM64 swap on aarch64
cargo run -- /path/to/jre/bin/java -jar Necesse.jar
cargo run -- /path/to/Songs\ of\ Syx\ Demo/songsofsyx   # Packr launcher

# forced same-arch JVM swap (mechanism proof)
NATIVIZER_FORCE_SWAP=1 cargo run -- /path/to/jre/bin/java -jar Necesse.jar

# measurement: JSON on stdout, child stdout -> stderr
cargo run -- --measure --json --ignore-start 10 run -- /path/to/jre/bin/java -jar Necesse.jar
cargo run -- report --json
```

`fingerprint` prints `key=value` lines ending in `match=true`/`decision=swap`.
The launcher prints `nativizer: key=value` lines to stderr and writes
`~/.local/state/nativizer/last-run.log` (plus `last-fallback.log`).

## Launch decisions

| Host | Default | `NATIVIZER_FORCE_SWAP=1` |
| --- | --- | --- |
| x86_64 | `inspect-only`: fingerprint, measure, run the original command | `swap`: resolve a host JVM and supervise the child |
| aarch64 | `swap` for verified profiles (Necesse, Songs of Syx Demo, Space Haven); unknown Java games fall back `unverified-profile` | `swap` even for unverified apps (mechanism proof) |

`--observe` forces the observation path on aarch64 (the FEX baseline for A/B);
`--no-measure` restores the old pure `exec` behaviour. `--fex-debug[=jit|tso|thunks]`
also forces observation and additionally captures FEX's own log, the game's
stdout/stderr and machine metadata under `~/.local/state/nativizer/fex/` for a
FEX-Emu bug report. The swap handles direct
`java -jar` commands and native Packr launchers whose `config.json` names the
main class/classpath (Songs of Syx, Space Haven), and requires the profile's Java
major. LibGDX games on ARM64 also stage an alias directory so Space Haven's
hardcoded `gdx64`/`gdx-freetype64` names resolve to ARM64 natives.

Failures fall back to the original command: missing/wrong-architecture/too-old
JVM, unverified profile (ARM), unhandled depot, pin mismatch (ARM production
path), spawn errors, known failure markers (`Could not load platform`,
`UnsatisfiedLinkError`, `SteamAPI.init=false`, `steamfailed`) and non-zero exits
inside the 10 s window. `NATIVIZER_NO_FALLBACK=1` exits instead of re-executing.

## Environment

| Variable | Effect |
| --- | --- |
| `NATIVIZER_FORCE_SWAP=1` | Swap even when the host already matches the depot |
| `NATIVIZER_JAVA` | Pin the runtime's `bin/java` |
| `NATIVIZER_NO_FALLBACK=1` | Do not re-exec the original command |
| `NATIVIZER_FEX_DEBUG=1` | Same as `--fex-debug` |
| `NATIVIZER_FEX_TEST=jit\|tso\|thunks` | FEX isolation override (implies the capture) |
| `NATIVIZER_FEX_DIR=<dir>` | FEX capture root (default `<state>/fex`) |
| `NATIVIZER_STEAMWORKS_LIB` | Stage `.so` files for LWJGL/Steamworks (and ARM64 aliases) |
| `NATIVIZER_PAYLOAD_DIR=<dir>` | Alternative payload tree (`<name>/<version>/linux-<arch>`) |
| `NATIVIZER_LIBGDX_LIBS` / `NATIVIZER_LWJGL_LIBS` | Legacy single-bundle overrides (staged with `gdx64` aliases) |
| `NATIVIZER_EXTRACT_DIR` / `NATIVIZER_LWJGL_VERSION` | Override extraction dir |
| `NATIVIZER_MEASURE` / `NATIVIZER_JSON` / `NATIVIZER_IGNORE_START` | Measurement on/off, JSON report, warm-up |
| `NATIVIZER_FPS` / `NATIVIZER_FPS_MARKER` / `NATIVIZER_MANGOHUD_LIB` | FPS source controls |
| `NATIVIZER_REPORT_DIR` / `NATIVIZER_MEASURE_VERBOSE` | Report location, per-sample lines |

## Layout

| File | Contents |
| --- | --- |
| `src/main.rs` | CLI, fingerprint constants, `.acf`/`vdf`/`release`/zip parsers |
| `src/launch.rs` | wrapper parsing, mode matrix, runtime resolver, supervision, fallback |
| `src/measure.rs` | sampler, `/proc` + `/sys` sensors, MangoHud CSV/markers, reports |
| `native-overrides/libgdx/1.12.1/linux-arm64/` | matching ARM64 LibGDX natives aliased for Space Haven |
| `.cargo/config.toml` | `aarch64-unknown-linux-gnu` linker (`aarch64-linux-gnu-gcc`) |
| `Cargo.toml` | std-only; release profile stripped/LTO |

Full user instructions: `doc/user-guide.md`. Build/deploy: `doc/plans/build-and-test.md`.

## Not implemented yet

Runtime cache population (downloading/pinning bundles), the save bridge, the
Armada manifest merge (`/etc/armada/native-swap.json` +
`~/.config/nativizer/overrides.json`), and ARM64 Steamworks natives. Those are
Phase 2/3; `necesse-sim` and `tools/odin` are the test beds. Measurement is
implemented (Phase 1.6); the plan is `doc/plans/measure.md`.
