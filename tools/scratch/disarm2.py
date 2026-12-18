#!/usr/bin/env python3
"""Disassemble a Mach-O arm64 region, naming import stubs and string operands."""
import sys, struct
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

path, start, n = sys.argv[1], int(sys.argv[2], 0), int(sys.argv[3], 0)
data = open(path, "rb").read()
slice_off = 0
if struct.unpack(">I", data[:4])[0] == 0xCAFEBABE:
    for i in range(struct.unpack(">I", data[4:8])[0]):
        ct, _, off, _, _ = struct.unpack(">iiIII", data[8 + i * 20: 8 + i * 20 + 20])
        if ct == 0x0100000C:
            slice_off = off
ncmds = struct.unpack("<I", data[slice_off + 16: slice_off + 20])[0]
p = slice_off + 32
segs, secs = [], []
symoff = nsyms = stroff = 0
indirectoff = nindirect = 0
for _ in range(ncmds):
    cmd, cmdsize = struct.unpack("<II", data[p:p + 8])
    if cmd == 0x19:
        name = data[p + 8:p + 24].rstrip(b"\0").decode()
        vm, sz, fo, fs = struct.unpack("<QQQQ", data[p + 24:p + 56])
        segs.append((name, vm, sz, fo, fs))
        nn = struct.unpack("<I", data[p + 64:p + 68])[0]
        sp = p + 72
        for _ in range(nn):
            sn = data[sp:sp + 16].rstrip(b"\0").decode()
            a, ss, o, rs1 = struct.unpack("<QQI", data[sp + 32:sp + 52]) + (struct.unpack("<I", data[sp + 68:sp + 72])[0],)
            secs.append((name + "," + sn, a, ss, o, rs1))
            sp += 80
    elif cmd == 0x2:  # LC_SYMTAB
        symoff, nsyms, stroff, _ = struct.unpack("<IIII", data[p + 8:p + 24])
    elif cmd == 0xB:  # LC_DYSYMTAB
        indirectoff, nindirect = struct.unpack("<II", data[p + 64:p + 72])
    p += cmdsize

def v2f(va):
    for _, vm, sz, fo, fs in segs:
        if vm <= va < vm + sz:
            return fo + (va - vm)
    return None

def strid(idx):
    if idx & (0x80000000 | 0x40000000):
        return ""
    o = slice_off + symoff + idx * 16
    strx = struct.unpack("<I", data[o:o + 4])[0]
    s = data[stroff + strx:]
    return s[:s.find(b"\0")].decode("utf-8", "replace")

stubmap = {}
stubsec = next((s for s in secs if s[0].endswith(",__stubs")), None)
if stubsec:
    for i in range(0, stubsec[2], 12):
        try:
            idx = struct.unpack("<I", data[slice_off + indirectoff + (stubsec[4] + i // 12) * 4:][:4])[0]
            stubmap[stubsec[1] + i] = strid(idx)
        except Exception:
            stubmap[stubsec[1] + i] = f"<stub {i//12}>"

md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
f = v2f(start)
insns = list(md.disasm(data[f:f + n], start))
for i, ins in enumerate(insns):
    note = ""
    if ins.mnemonic == "bl" and ins.op_str.startswith("#"):
        tgt = int(ins.op_str[1:], 16)
        if tgt in stubmap:
            note = f"   ; {stubmap[tgt]}"
    if ins.mnemonic in ("adr", "adrp"):
        try:
            t = ins.address + int(ins.op_str.split(",")[1].strip().lstrip("#"), 16) if ins.mnemonic == "adr" else None
        except Exception:
            t = None
        if t:
            s = data[t:data.find(b"\0", t)]
            if all(32 <= c < 127 for c in s) and 2 <= len(s) <= 80:
                note = f"   ; \"{s.decode()}\""
    print(f"{ins.address:#x}: {ins.mnemonic:<9} {ins.op_str}{note}")
