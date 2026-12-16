#!/usr/bin/env python3
"""Symbolise thread stacks taken from an ELF core dump.

The retail libgallium has no .symtab and no debug info, so its frames come back
as `libgallium-26.3.1.so+0x<offset>`. Our own build of the same source has a
matching layout (verified byte-for-byte on the call site in
doc/plans/eden-fex-crash.md §17), so its `nm -n` output names those offsets.

usage:
  mesa-stack-symbolise.py --syms mesa-syms.txt [--maps maps.txt] STACKFILE [...]

STACKFILE is the text output of any unwinder (eu-stack, coredumpctl info,
`thread apply all bt`).  Three line shapes are understood:
  #0  0x0000ffff91d06064                          bare address -> --maps lookup
  #0  0x0000ffffabc12345 libgallium-26.3.1.so+0x64ac84   module+offset
  TID 2172921: / Thread 7 "gdrv0":                headers are passed through
`<unknown>`/`n/a` frames are annotated, not dropped, so nothing silently
disappears from a stack that upstream will read.
"""
import argparse
import bisect
import re
import sys

FRAME = re.compile(
    r"(?P<addr>0x[0-9a-fA-F]{6,})(?:\s+(?:in\s+)?(?P<mod>[^\s+]+)\+(?P<off>0x[0-9a-fA-F]+))?"
)
MAPLINE = re.compile(r"^(?P<start>[0-9a-f]+)-(?P<end>[0-9a-f]+)\s+\S+\s+(?P<off>[0-9a-f]+)\s+\S+\s+\d+\s*(?P<path>.*)$")


def load_syms(path):
    addrs, names = [], []
    for line in open(path, errors="replace"):
        parts = line.split()
        if len(parts) >= 3:
            try:
                a = int(parts[0], 16)
            except ValueError:
                continue
            addrs.append(a)
            names.append(parts[2])
    order = sorted(range(len(addrs)), key=addrs.__getitem__)
    return [addrs[i] for i in order], [names[i] for i in order]


def sym_for(addrs, names, target):
    i = bisect.bisect_right(addrs, target) - 1
    if i < 0:
        return None
    return f"{names[i]}+0x{target - addrs[i]:x}"


def load_maps(path):
    out = []
    for line in open(path, errors="replace"):
        m = MAPLINE.match(line.strip())
        if m and m.group("path").startswith("/"):
            out.append((int(m.group("start"), 16), int(m.group("end"), 16),
                        int(m.group("off"), 16), m.group("path")))
    return out


def map_addr(maps, addr):
    for start, end, off, path in maps:
        if start <= addr < end:
            return path, off + (addr - start)
    return None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--syms", required=True, help="nm -n output of the symbolised build")
    ap.add_argument("--maps", help="maps.txt taken from the live process")
    ap.add_argument("--module", default="libgallium", help="module name substring to name")
    ap.add_argument("stacks", nargs="+")
    args = ap.parse_args()

    addrs, names = load_syms(args.syms)
    maps = load_maps(args.maps) if args.maps else []
    print(f"# {len(addrs)} symbols from {args.syms}"
          + (f", {len(maps)} file mappings from {args.maps}" if maps else ""))
    print("# frames are shown as  address  module+offset  ->  function+offset")

    for path in args.stacks:
        print(f"\n===== {path} =====")
        for line in open(path, errors="replace"):
            line = line.rstrip("\n")
            if not line.strip():
                continue
            m = FRAME.search(line)
            if not m:
                print(line)
                continue
            addr = int(m.group("addr"), 16)
            mod, off = m.group("mod"), m.group("off")
            if mod is None and maps:
                p, fo = map_addr(maps, addr)
                if p:
                    mod, off = p.split("/")[-1], hex(fo)
            if mod and args.module in mod and off is not None:
                name = sym_for(addrs, names, int(off, 16))
                if name:
                    print(f"{line}\n      -> {name}")
                    continue
                print(f"{line}\n      -> (offset outside the symbolised build's tables)")
                continue
            if mod:
                print(f"{line}\n      -> {mod}+{off} (no symbols needed/available)")
            else:
                print(f"{line}\n      -> unresolved (anonymous/JIT/truncated mapping)")


if __name__ == "__main__":
    main()
