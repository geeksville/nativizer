#!/usr/bin/env python3
"""Resolve Mach-O arm64 __stubs addresses to imported symbol names."""
import sys, struct
path = sys.argv[1]
data = open(path, "rb").read()
slice_off = 0
if struct.unpack(">I", data[:4])[0] == 0xCAFEBABE:
    for i in range(struct.unpack(">I", data[4:8])[0]):
        ct, _, off, _, _ = struct.unpack(">iiIII", data[8 + i * 20: 8 + i * 20 + 20])
        if ct == 0x0100000C:
            slice_off = off
ncmds = struct.unpack("<I", data[slice_off + 16: slice_off + 20])[0]
p = slice_off + 32
segments, sections, dysym = [], [], None
symoff = nsyms = stroff = 0
for _ in range(ncmds):
    cmd, cmdsize = struct.unpack("<II", data[p:p + 8])
    if cmd == 0x19:
        name = data[p + 8:p + 24].rstrip(b"\0").decode()
        vm, sz, fo, fs = struct.unpack("<QQQQ", data[p + 24:p + 56])
        segments.append((name, vm, sz, fo, fs))
        n = struct.unpack("<I", data[p + 64:p + 68])[0]
        sp = p + 72
        for _ in range(n):
            sn = data[sp:sp + 16].rstrip(b"\0").decode()
            a, ss, o = struct.unpack("<QQI", data[sp + 32:sp + 52])
            sections.append((name + "," + sn, a, ss, o))
            sp += 80
    elif cmd == 0xB:  # LC_SYMTAB
        symoff, nsyms, stroff, strsize = struct.unpack("<IIII", data[p + 8:p + 24])
    elif cmd == 0xB2:  # LC_DYSYMTAB
        dysym = struct.unpack("<IIIIIIIIIIIIIIIIIIII", data[p + 8:p + 88])
    p += cmdsize

def vm2f(va):
    for _, vm, sz, fo, fs in segments:
        if vm <= va < vm + sz:
            return fo + (va - vm)
    return None

def sym_at_symidx(idx):
    o = slice_off + symoff + idx * 16
    strx, typ, sect, desc, val = struct.unpack("<IBBhQ", data[o:o + 16])
    s = data[stroff + strx:]
    return s[:s.find(b"\0")].decode("utf-8", "replace")

# indirect symbol table
indirectoff, nindirect = dysym[12], dysym[13]
stub = next(s for s in sections if s[0].endswith(",__stubs"))
for i in range(0, stub[2], 12):
    # adrp x16, page; ldr x16,[x16,#off]; br x16  -> the ldr's target is a pointer in __got/__la_symbol_ptr
    va = stub[1] + i
    f = stub[3] + i
    words = struct.unpack("<III", data[f:f + 12])
    # decode adrp x16 + ldr x16
    adrp = words[0]
    ldr = words[1]
    immhi = (adrp >> 5) & 0x7FFFF
    immlo = (adrp >> 29) & 3
    off = (immhi << 2) | immlo
    if off & (1 << 20):
        off -= 1 << 21
    page = (va & ~0xFFF) + (off << 12)
    lo12 = (ldr >> 10) & 0xFFF
    tgt = page + (lo12 * 8)
    # find symbol via indirect table: the pointer is in __got/__la_symbol_ptr; use the value
    f2 = vm2f(tgt)
    ptr = struct.unpack("<Q", data[f2:f2 + 8])[0] if f2 is not None else 0
    # fallback: try indirect index computed from section
    name = ""
    print(f"{va:#x}: -> {tgt:#x}  ptr={ptr:#x}")
