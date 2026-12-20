#!/usr/bin/env python3
"""Machlator shader dump / IR3 reader (Len's Island Phase 2, doc/plans/lens-optim.md).

Answers the Phase 2 question "which real shaders are inside RP#20 and what is in
them?" from the artifacts of sessions 20261220-234348-len-s-island (GPU top +
`GPU pass PSOs` + automatic shader dumps), 20261220-234723-len-s-island
(hot-pipeline IR3 + `machlator_texdump` of the third pair) and
20261220-234951-len-s-island (`machlator_skip_passes` A/B):

  msl  <file.air.bc|shaders-dir> [outdir]
      Unpack the MSL source Machlator stores in MLRMSL01 `.air.bc` dumps.
  ir3  <machlator_full.log> [outdir]
      Split `IR3 <key> <stage> | ...` lines into one file per pipeline/stage and
      print the per-vertex loop body stats (59 instr, ldg/ldc, stalls, 64-bit
      BDA chain) of the VS stages.
  pso  <machlator_full.log> [rt-id]
      Print the one-time `GPU pass PSOs` breakdown lines (default id=0x100004b3,
      the RP#20 target; `all` for every line).
"""
import argparse
import collections
import pathlib
import re
import struct
import sys

MAGIC = b"MLRMSL01"


def unpack_msl(path: pathlib.Path):
    b = path.read_bytes()
    if b[:8] != MAGIC:
        raise ValueError(f"{path}: not an MLRMSL01 MSL dump")
    pos = 8

    def get_str():
        nonlocal pos
        n = struct.unpack_from("<I", b, pos)[0]
        pos += 4
        s = b[pos:pos + n].decode("utf-8", "replace")
        pos += n
        return s

    entry = get_str()
    ndef = struct.unpack_from("<I", b, pos)[0]
    pos += 4
    defines = [(get_str(), get_str()) for _ in range(ndef)]
    source = get_str()
    if pos != len(b):
        raise ValueError(f"{path}: {len(b) - pos} trailing bytes")
    return entry, defines, source


def cmd_msl(args):
    p = pathlib.Path(args.path)
    files = sorted(p.glob("*.air.bc")) if p.is_dir() else [p]
    outdir = pathlib.Path(args.outdir) if args.outdir else None
    if outdir:
        outdir.mkdir(parents=True, exist_ok=True)
    for f in files:
        entry, defines, source = unpack_msl(f)
        if outdir:
            out = outdir / (f.name + ".msl")
            out.write_text(source)
            print(f"{f.name}: entry={entry} defines={len(defines)} bytes={len(source)} -> {out}")
        else:
            print(f"// {f.name}: entry={entry} defines={defines}")
            print(source)


def loop_stats(lines):
    labels = {}
    jumps = []
    for i, line in enumerate(lines):
        m = re.match(r"^(l\d+):$", line.strip())
        if m:
            labels[m.group(1)] = i
        m = re.search(r"jump #(l\d+)", line)
        if m:
            jumps.append((i, m.group(1)))
    out = []
    for ji, lab in jumps:
        if lab not in labels or labels[lab] >= ji:
            continue
        body = lines[labels[lab] + 1:ji + 1]
        ins = [x.strip() for x in body if x.strip() and not x.strip().startswith(";")]
        out.append({
            "label": lab,
            "instr": len(ins),
            "ldg": sum("ldg" in x for x in ins),
            "ldc": sum("ldc" in x for x in ins),
            "sy": sum("(sy)" in x for x in ins),
            "rpt": sum("(rpt" in x for x in ins),
            "bda64": sum(("cmps.u.lt" in x or "ashr.b" in x or "cov.u16s32" in x) for x in ins),
        })
    return out


def cmd_ir3(args):
    log = pathlib.Path(args.log).read_text(errors="replace").splitlines()
    outdir = pathlib.Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    stages = collections.defaultdict(list)
    for line in log:
        if "IR3 " not in line or " | " not in line:
            continue
        after = line.split("IR3 ", 1)[1]
        prefix, ins = after.split(" | ", 1)
        # prefix = "<key> <stage>" with key = vs:<hash>[+fs:<hash>] and stage = VS | FS | Binning VS
        m = re.match(r"((?:vs|cs|fs):[0-9a-f]+(?:\+fs:[0-9a-f]+)?) (VS|FS|Binning VS)$", prefix.strip())
        if not m:
            continue
        stages[(m.group(1), m.group(2))].append(ins)
    for (key, stage), lines in sorted(stages.items()):
        fn = key.replace(":", "_").replace("+", "_") + "_" + stage.replace(" ", "_") + ".txt"
        (outdir / fn).write_text("\n".join(lines) + "\n")
        stats = loop_stats(lines) if "VS" in stage else []
        loop = f" loop={stats}" if stats else ""
        print(f"{fn}: {len(lines)} lines{loop}")


def cmd_pso(args):
    for line in pathlib.Path(args.log).read_text(errors="replace").splitlines():
        if "GPU pass PSOs:" not in line:
            continue
        if args.rt != "all" and f"rt id={args.rt}" not in line:
            continue
        print(line)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("msl")
    p.add_argument("path")
    p.add_argument("outdir", nargs="?")
    p.set_defaults(func=cmd_msl)
    p = sub.add_parser("ir3")
    p.add_argument("log")
    p.add_argument("outdir")
    p.set_defaults(func=cmd_ir3)
    p = sub.add_parser("pso")
    p.add_argument("log")
    p.add_argument("rt", nargs="?", default="0x100004b3")
    p.set_defaults(func=cmd_pso)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
