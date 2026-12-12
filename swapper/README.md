# nativizer launcher

Rust, std-only, single binary. Scope: the fingerprinter plus the Phase 1.5
launcher — the thing that a Steam launch option calls as `nativizer %command%`.

```bash
cargo fmt --check
cargo clippy --all-targets
cargo test                    # 35 unit tests
cargo build --release

# inspect an install
cargo run -- fingerprint --steam-root "$HOME/.steam/steam"

# wrapper mode: observation + measurement on x86_64, ARM64 swap on aarch64
cargo run -- /path/to/jre/bin/java -jar Necesse.jar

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
| aarch64 | `swap`: ARM64 runtime from `~/.local/share/nativizer/runtimes/*/bin/java` | `swap` with extra diagnostics |

`--observe` forces the observation path on aarch64 (the FEX baseline for A/B);
`--no-measure` restores the old pure `exec` behaviour.

Failures fall back to the original command: missing/wrong-architecture JVM,
architecture mismatch, unhandled depot, pin mismatch (ARM production path),
spawn errors, known failure markers (`Could not load platform`,
`UnsatisfiedLinkError`, `SteamAPI.init=false`, `steamfailed`) and non-zero exits
inside the 10 s window. `NATIVIZER_NO_FALLBACK=1` exits instead of re-executing.

## Environment

| Variable | Effect |
| --- | --- |
| `NATIVIZER_FORCE_SWAP=1` | Swap even when the host already matches the depot |
| `NATIVIZER_JAVA` | Pin the runtime's `bin/java` |
| `NATIVIZER_NO_FALLBACK=1` | Do not re-exec the original command |
| `NATIVIZER_STEAMWORKS_LIB` | Copy `.so` files into LWJGL's extraction dir |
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
| `.cargo/config.toml` | `aarch64-unknown-linux-gnu` linker (`aarch64-linux-gnu-gcc`) |
| `Cargo.toml` | std-only; release profile stripped/LTO |

Full user instructions: `doc/user-guide.md`. Build/deploy: `doc/plans/build-and-test.md`.

## Not implemented yet

Runtime cache population (downloading/pinning bundles), the save bridge, the
Armada manifest merge (`/etc/armada/native-swap.json` +
`~/.config/nativizer/overrides.json`), and ARM64 Steamworks natives. Those are
Phase 2/3; `necesse-sim` and `tools/odin` are the test beds. Measurement is
implemented (Phase 1.6); the plan is `doc/plans/measure.md`.
