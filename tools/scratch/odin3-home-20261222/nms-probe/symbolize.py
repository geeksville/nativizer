#!/usr/bin/env python3
"""Symbolize the addresses Machlator prints for No Man's Sky (and for Machlator).

Machlator's frame-stall sampler prints frames as `<module>+0x<offset>`, e.g.

    < No Man's Sky+0x3171108  -[WindowNotificationHelper initialize:]+0x1ec
    < machlator+0x87907c

The game's Mach-O keeps a full symbol table (1.17 M entries for build 4.70), so the
guest side can be named exactly. Machlator's own side needs an *unstripped* build
(`tools/build-machlator.sh`); the stripped release binary has no names.

Runs on the device (the game is 31 GB and stays there):

    python3 symbolize.py 0x3171108 0x3debf4            # guest offsets
    python3 symbolize.py --log ~/nms-probe/run1.log    # every frame in a log
    python3 symbolize.py --machlator ~/mlr/machlator --log run1.log

Plain file offsets throughout: the arm64 slice of the fat binary is located from
the fat header and `__TEXT` starts at file offset 0 inside it, so
`guest_address = 0x100000000 + printed_offset`.
"""

from __future__ import annotations

import argparse
import bisect
import os
import re
import shutil
import struct
import subprocess
import sys

DEFAULT_APP = "/run/media/armada/sd512/steamapps/common/No Man's Sky/No Man's Sky.app"
GUEST_BASE = 0x100000000  # __TEXT vmaddr, i.e. the base the log's offsets count from
ARM64 = 0x0100000C
FAT_MAGIC = 0xCAFEBABE
MH_MAGIC_64 = 0xFEEDFACF
LC_SYMTAB = 0x2
FRAME_RE = re.compile(r"(No Man's Sky|machlator)\s*\+\s*0x([0-9a-f]+)")  # stall samples and crash reports


class Symbols:
    """Sorted (address, name) pairs with a nearest-symbol lookup."""

    def __init__(self, syms: list[tuple[int, str]]):
        syms.sort()
        self.syms = syms
        self.keys = [s[0] for s in syms]

    def lookup(self, addr: int) -> str:
        i = bisect.bisect_right(self.keys, addr) - 1
        if i < 0:
            return "?"
        val, name = self.syms[i]
        delta = addr - val
        return f"{name}+{delta:#x}" if delta else name


def demangler():
    """c++filt when the host has it (the device does not); names stay mangled otherwise."""
    if not shutil.which("c++filt"):
        return lambda s: s
    def run(name: str) -> str:
        if not name.startswith("_"):
            return name
        try:
            out = subprocess.run(["c++filt", name], capture_output=True, text=True, timeout=5)
        except Exception:
            return name
        return out.stdout.strip() or name
    return run


class MachO(Symbols):
    """Symbols of the arm64 slice of a Mach-O file (fat or thin, stripped or not)."""

    def __init__(self, path: str):
        syms: list[tuple[int, str]] = []
        with open(path, "rb") as f:
            slice_off = 0
            if struct.unpack(">I", f.read(4))[0] == FAT_MAGIC:
                for _ in range(struct.unpack(">I", f.read(4))[0]):
                    cputype, _sub, off, _size, _align = struct.unpack(">iiIII", f.read(20))
                    if cputype == ARM64:
                        slice_off = off
            f.seek(slice_off)
            magic, _ct, _cs, _ft, ncmds, _sc, _fl, _rs = struct.unpack("<IiiIIIII", f.read(32))
            if magic != MH_MAGIC_64:
                raise SystemExit(f"{path}: not a 64-bit Mach-O slice (magic {magic:#x})")
            f.seek(slice_off + 32)
            symtab = None
            for _ in range(ncmds):
                cmd, cmdsize = struct.unpack("<II", f.read(8))
                body = f.read(cmdsize - 8)
                if cmd == LC_SYMTAB:
                    symtab = struct.unpack("<IIII", body[:16])
            if not symtab or not symtab[1]:
                raise SystemExit(f"{path}: no symbol table (stripped)")
            symoff, nsyms, stroff, _strsize = symtab
            f.seek(slice_off + symoff)
            raw = f.read(nsyms * 16)
            f.seek(slice_off + stroff)
            strings = f.read()
            for k in range(nsyms):
                strx, _typ, _sect, _desc, val = struct.unpack_from("<IBBhQ", raw, k * 16)
                if not val:
                    continue
                end = strings.find(b"\0", strx)
                name = strings[strx:end].decode("utf-8", "replace")
                if name:
                    syms.append((val, name))
        super().__init__(syms)


class Elf(Symbols):
    """Symbols of an unstripped ELF (Machlator's own runtime), by file offset."""

    def __init__(self, path: str):
        syms: list[tuple[int, str]] = []
        data = open(path, "rb").read()
        if data[:4] != b"\x7fELF" or data[4] != 2:
            raise SystemExit(f"{path}: not a 64-bit ELF")
        shoff = struct.unpack_from("<Q", data, 0x28)[0]
        shentsize = struct.unpack_from("<H", data, 0x3A)[0]
        shnum = struct.unpack_from("<H", data, 0x3C)[0]
        secs = []
        for i in range(shnum):
            entry = struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * shentsize)
            secs.append(dict(typ=entry[1], off=entry[4], size=entry[5], link=entry[6], entsize=entry[9]))
        for s in secs:
            if s["typ"] != 11:  # SHT_SYMTAB
                continue
            strings = secs[s["link"]]["off"]
            for k in range(s["size"] // s["entsize"]):
                o = s["off"] + k * s["entsize"]
                nm, _info, _other, shndx, val, _sz = struct.unpack_from("<IBBHQQ", data, o)
                if not val or not shndx:
                    continue
                end = data.find(b"\0", strings + nm)
                name = data[strings + nm:end].decode("utf-8", "replace")
                if name:
                    syms.append((val, name))
        super().__init__(syms)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("offsets", nargs="*", help="guest offsets to name (0x… or decimal)")
    ap.add_argument("--app", default=os.environ.get("NMS_APP", DEFAULT_APP), help="No Man's Sky.app")
    ap.add_argument("--machlator", help="an unstripped machlator ELF, to name `machlator+0x…` frames")
    ap.add_argument("--log", action="append", default=[], help="read one or more Machlator logs")
    args = ap.parse_args(argv)

    guest = MachO(os.path.join(args.app, "Contents/MacOS/No Man's Sky"))
    host = Elf(args.machlator) if args.machlator else None
    demangle = demangler()

    def name(module: str, off: int) -> str:
        if module == "No Man's Sky":
            return demangle(guest.lookup(GUEST_BASE + off))
        return demangle(host.lookup(off)) if host else "(needs --machlator: an unstripped build)"

    for o in args.offsets:
        off = int(o, 0)
        print(f"0x{off:x} -> {name('No Man\'s Sky', off)}")

    for log in args.log:
        print(f"== {log}")
        seen: dict[tuple[str, int], str] = {}
        with open(log, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                fresh = False
                for module, hexoff in FRAME_RE.findall(line):
                    key = (module, int(hexoff, 16))
                    if key not in seen:
                        seen[key] = name(module, key[1])
                        fresh = True
                if fresh:
                    # the frame walk and the stall samples both print one frame per line, so the
                    # line itself is the context ("PC: …", "#03 …", "< tid …")
                    print(f"  {line.strip()[:110]}")
                    for (module, off), sym in seen.items():
                        print(f"    {module}+{off:#x} = {sym}")
                    seen = {}
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
