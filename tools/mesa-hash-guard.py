#!/usr/bin/env python3
"""Apply (or revert) the 'empty table' guard in Mesa's hash_table_search().

Why: on this device `hash_table_search()` (`src/util/hash_table.c`) faults on a
near-NULL `ht->table` (`entry = ht->table + hash_address` -> `entry->present`),
reached from Mesa's threaded-context worker (`gdrv0`) while Eden Crafters does
GL work.  The fault address is `hash_address*entry_size + 4`, which is why it is
small and varies (0x13c / 0xdc / 0x25c / 0x31c).  The guard turns the crash into
a plain not-found result; the underlying reason the table is unusable (never
inserted, or a stale/freed owner) still has to be found in the caller - see
`doc/plans/eden-fex-crash.md` section 16.

Usage:
  tools/mesa-hash-guard.py [--revert] [PATH]     # PATH = .../src/util/hash_table.c
"""
import argparse
import pathlib
import sys

ANCHOR = """hash_table_search(const struct hash_table *ht, uint32_t hash, const void *key)
{
   uint32_t size = ht->size;
"""

GUARD = """   /* Empty, never-inserted or raced table: there is nothing to match, and
    * ht->table is NULL (or being replaced), so walking it would fault. */
   if (!ht->table)
      return NULL;

"""

MARK = "if (!ht->table)"


def default_path() -> pathlib.Path:
    return (pathlib.Path.home() / "mesa-build" / "mesa-26.3.1" /
            "src" / "util" / "hash_table.c")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?", default=str(default_path()))
    ap.add_argument("--revert", action="store_true")
    args = ap.parse_args()

    path = pathlib.Path(args.path)
    if not path.is_file():
        sys.exit(f"mesa-hash-guard: no such file: {path}")
    text = path.read_text()

    if args.revert:
        if MARK not in text:
            print("mesa-hash-guard: guard not present, nothing to revert")
            return 0
        path.write_text(text.replace(GUARD, "", 1))
        print(f"mesa-hash-guard: reverted in {path}")
        return 0

    if MARK in text:
        print(f"mesa-hash-guard: already applied in {path}")
        return 0
    if ANCHOR not in text:
        sys.exit(f"mesa-hash-guard: anchor missing in {path} (Mesa changed?)")
    path.write_text(text.replace(ANCHOR, ANCHOR + GUARD, 1))
    print(f"mesa-hash-guard: guard applied to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
