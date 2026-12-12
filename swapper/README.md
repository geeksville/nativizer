# nativizer launcher (skeleton)

Rust, std-only, single static-ish binary. Current scope: argument handling and
the deterministic fingerprinter that decides whether a Steam install matches the
pinned Necesse contract.

```bash
cargo fmt --check
cargo clippy --all-targets
cargo test
cargo run -- fingerprint --steam-root "$HOME/.steam/steam"
```

Output is `key=value` lines, ending with:

```text
match=true
decision=swap
```

`decision` is one of `swap`, `already-native`, `fallback-version-mismatch`,
`fallback-unhandled-depot`, `fallback-unknown-arch`.

## Layout

| File | Contents |
| --- | --- |
| `src/main.rs` | CLI, fingerprint constants, `.acf`/`vdf`/`release`/zip parsers, unit tests |
| `.cargo/config.toml` | `aarch64-unknown-linux-gnu` linker (`aarch64-linux-gnu-gcc`) |
| `Cargo.toml` | release profile: `opt-level="z"`, LTO, `panic=abort`, stripped |

## Cross-compiling

```bash
distrobox enter ubuntu-dev2 -- bash -lc \
  'cd swapper && cargo build --release --target aarch64-unknown-linux-gnu'
```

Full instructions (toolchain setup, qemu smoke test, deploying to the Odin 3):
`doc/plans/build-and-test.md`.

## Not implemented yet

Runtime resolver, env/sanitizer, save bridge, watchdog with FEX fallback, Steam
launch-option integration, manifest merge (`/etc/armada/native-swap.json` +
`~/.config/nativizer/overrides.json`). Those are Phase 3; the sim and the
`tools/odin` harness are the test beds.
