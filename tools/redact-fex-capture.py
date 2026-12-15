#!/usr/bin/env python3
"""Redact a nativizer FEX capture before it is attached to a public issue.

The capture is raw runtime output: a game's own stdout can name the Steam
persona and account, and home paths name the device user. Rule 1 of
.clinerules/privacy-rules.md is "redact at capture time"; this is the
last-check tool for everything a capture could not know about.

usage:
  tools/redact-fex-capture.py <capture-dir> <out-dir> [--name NAME]...

<out-dir> must differ from <capture-dir>; the source stays untouched. Every
regular file is copied and rewritten (binary-safe: patterns are ASCII byte
regexes, the rest of the bytes pass through unchanged), except the `last`
symlink. The persona name is not derivable, so pass it with --name.
"""

import argparse
import pathlib
import re
import shutil
import sys

# (pattern, replacement). Order matters: the "persona (SteamID64)" rule runs
# before the bare SteamID rules so the name is removed too.
RULES = [
    (re.compile(rb"([A-Za-z0-9_.\-]{2,64}) \(7656119\d{10}\)"), b"<user> (<steamid64>)"),
    (re.compile(rb"7656119\d{10}"), b"<steamid64>"),
    (re.compile(rb"\[U:1:\d+\]"), b"<steamid3>"),
    (re.compile(rb"STEAM_\d:\d:\d+"), b"<steamid2>"),
    (re.compile(rb"(?m)^(SteamUser|SteamAppUser)=.*$"), rb"\1=<redacted>"),
    (re.compile(rb"/var/home/[^/\s\"']+"), b"/var/home/<user>"),
    (re.compile(rb"/home/[^/\s\"']+"), b"/home/<user>"),
    (re.compile(rb"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"), b"<email>"),
]

# Skip absurdly large files instead of rewriting them in memory.
MAX_BYTES = 256 * 1024 * 1024


def named_rules(names):
    rules = []
    for name in names:
        pattern = re.compile(rb"(?<![A-Za-z0-9_])" + re.escape(name.encode()) + rb"(?![A-Za-z0-9_])")
        rules.append((pattern, b"<user>"))
    return rules


def redact(data, rules):
    counts = []
    for pattern, replacement in rules:
        data, hits = pattern.subn(replacement, data)
        if hits:
            counts.append((pattern.pattern.decode("ascii", "replace"), hits))
    return data, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("capture", type=pathlib.Path)
    parser.add_argument("out", type=pathlib.Path)
    parser.add_argument(
        "--name",
        action="append",
        default=[],
        metavar="NAME",
        help="extra literal to redact as <user> (e.g. the Steam persona); repeatable",
    )
    args = parser.parse_args()

    src = args.capture.resolve()
    dst = args.out.resolve()
    if not src.is_dir():
        sys.exit(f"redact: not a directory: {src}")
    if src == dst or src in dst.parents:
        sys.exit("redact: <out-dir> must be outside <capture-dir>")

    rules = named_rules(args.name) + RULES
    total = {}
    copied = 0
    skipped = []
    for path in sorted(src.rglob("*")):
        relative = path.relative_to(src)
        target = dst / relative
        if path.is_symlink() or path.is_dir():
            continue
        if not path.is_file():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        size = path.stat().st_size
        if size > MAX_BYTES:
            skipped.append((relative, size))
            continue
        data, counts = redact(path.read_bytes(), rules)
        target.write_bytes(data)
        copied += 1
        for pattern, hits in counts:
            total[pattern] = total.get(pattern, 0) + hits

    print(f"redact: wrote {copied} file(s) to {dst}")
    for pattern, hits in sorted(total.items()):
        print(f"  {pattern!r}: {hits}")
    if not total:
        print("  (no PII patterns matched; --name may still be needed)")
    for relative, size in skipped:
        print(f"  skipped (too large): {relative} ({size} B)")
    return 0


if __name__ == "__main__":
    sys.exit(main())