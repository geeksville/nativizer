#!/usr/bin/env python3
"""Analyse an ELF core's notes: name every thread and locate its PC.

Reads `eu-readelf -n <core>` output plus a tid->comm map, and reports, for each
thread, the module + offset its program counter falls in (using the core's own
NT_FILE table, so the module files do not have to exist locally).

usage: core-notes-analysis.py NOTES.txt [--tidmap tidmap.txt] [--eustack eu.txt]
"""
import argparse
import re

NTFILE = re.compile(r"^\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+(\S.*?)\s*$")
REG = re.compile(r"(x\d+|sp|pc|pstate|fpvalid):\s*([-\d]+|0x[0-9a-f]+)")


def load_ranges(lines):
    rng = []
    for line in lines:
        m = NTFILE.match(line)
        if m:
            rng.append((int(m.group(1), 16), int(m.group(2), 16),
                        int(m.group(3), 16), m.group(4)))
    return rng


def locate(rng, addr):
    best = None
    for start, end, off, path in rng:
        if start <= addr < end:
            cand = (path, off + (addr - start), end - start)
            if best is None or cand[1] < best[1]:
                best = cand
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("notes")
    ap.add_argument("--tidmap")
    ap.add_argument("--eustack")
    a = ap.parse_args()
    lines = open(a.notes, errors="replace").read().splitlines()
    rng = load_ranges(lines)

    # threads, in core order (the first PRSTATUS belongs to the crashing thread)
    threads, cur = [], None
    for line in lines:
        if "PRSTATUS" in line:
            cur = {}
            threads.append(cur)
            continue
        if cur is None:
            continue
        for k, v in REG.findall(line):
            cur[k] = int(v, 0) if not v.startswith("0x") else int(v, 16)

    names = {}
    if a.tidmap:
        for line in open(a.tidmap, errors="replace"):
            p = line.split()
            if len(p) == 2 and p[0].isdigit():
                names[int(p[0])] = p[1]

    print(f"# {len(rng)} mappings, {len(threads)} threads\n")
    print(f"{'tid':>8} {'comm':<18} {'pc':>18}  module+offset")
    for t in threads:
        tid = t.get("pid")
        pc = t.get("pc")
        if pc is None:
            continue
        loc = locate(rng, pc)
        where = f"{loc[0].split('/')[-1]}+0x{loc[1]:x}" if loc else "anonymous/JIT"
        print(f"{tid:>8} {names.get(tid, '?'):<18} {pc:#018x}  {where}")

    first = threads[0] if threads else {}
    tid = first.get("pid")
    print(f"\n=== crashing thread: tid {tid} ({names.get(tid, '?')}) ===")
    for k in ("pc", "sp", "x0", "x1", "x2", "x8", "x19", "x20", "x21", "x22",
              "x23", "x24", "x25", "x26", "x27", "x28", "x29", "x30"):
        if k in first:
            v = first[k]
            loc = locate(rng, v) if k in ("pc", "x30", "x29") else None
            extra = f"   <- {loc[0].split('/')[-1]}+0x{loc[1]:x}" if loc else ""
            print(f"  {k:>4} = {v:#018x}{extra}")

    if a.eustack:
        print("\n=== eu-stack frames of the crashing thread, located ===")
        block = False
        for line in open(a.eustack, errors="replace"):
            if line.startswith("TID"):
                if block:
                    break
                block = (f"TID {tid}:" in line)
                if block:
                    print(line.rstrip())
                continue
            if not block:
                continue
            m = re.match(r"#(\d+)\s+0x([0-9a-f]+)", line)
            if m:
                addr = int(m.group(2), 16)
                loc = locate(rng, addr)
                where = f"{loc[0].split('/')[-1]}+0x{loc[1]:x}" if loc else "unresolved"
                print(f"  #{m.group(1):<3} {addr:#018x}  {where}")
            else:
                print("  " + line.rstrip())


if __name__ == "__main__":
    main()
