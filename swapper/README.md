# nativizer launcher

Rust, std-only, single binary. Scope: the fingerprinter plus the Phase 1.5
launcher — the thing that a Steam launch option calls as `nativizer %command%`.

```bash
cargo fmt --check
cargo clippy --all-targets
cargo test                    # 24 unit tests
cargo build --release

# inspect an install
cargo run -- fingerprint --steam-root "$HOME/.steam/steam"

# wrapper mode: observation on x86_64, ARM64 swap on aarch64
cargo run -- /path/to/jre/bin/java -jar Necesse.jar

# forced same-arch JVM swap (mechanism proof)
NATIVIZER_FORCE_SWAP=1 cargo run -- /path/to/jre/bin/java -jar Necesse.jar
```

`fingerprint` prints `key=value` lines ending in `match=true`/`decision=swap`.
The launcher prints `nativizer: key=value` lines to stderr and writes
`~/.local/state/nativizer/last-run.log` (plus `last-fallback.log`).

## Launch decisions

| Host | Default | `NATIVIZER_FORCE_SWAP=1` |
| --- | --- | --- |
| x86_64 | `inspect-only`: fingerprint, print facts, `exec` the original command | `swap`: resolve a host JVM and supervise the child |
| aarch64 | `swap`: ARM64 runtime from `~/.local/share/nativizer/runtimes/*/bin/java` | `swap` with extra diagnostics |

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

## Layout

| File | Contents |
| --- | --- |
| `src/main.rs` | CLI, fingerprint constants, `.acf`/`vdf`/`release`/zip parsers |
| `src/launch.rs` | wrapper parsing, mode matrix, runtime resolver, supervision, fallback |
| `.cargo/config.toml` | `aarch64-unknown-linux-gnu` linker (`aarch64-linux-gnu-gcc`) |
| `Cargo.toml` | std-only; release profile stripped/LTO |

Full user instructions: `doc/user-guide.md`. Build/deploy: `doc/plans/build-and-test.md`.

## Not implemented yet

Runtime cache population (downloading/pinning bundles), the save bridge, the
Armada manifest merge (`/etc/armada/native-swap.json` +
`~/.config/nativizer/overrides.json`), and ARM64 Steamworks natives. Those are
Phase 2/3; `necesse-sim` and `tools/odin` are the test beds.
