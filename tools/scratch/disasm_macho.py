#!/usr/bin/env python3
import sys, struct
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

path, vmaddr, n = sys.argv[1], int(sys.argv[2], 0), int(sys.argv[3], 0)
data = open(path, "rb").read()

# fat?
slice_off = 0
if struct.unpack(">I", data[:4])[0] == 0xCAFEBABE:
    nfat = struct.unpack(">I", data[4:8])[0]
    for i in range(nfat):
        cputype, sub, off, size, align = struct.unpack(">iiIII", data[8 + i * 20: 8 + i * 20 + 20])
        if cputype == 0x0100000C:
            slice_off = off
magic, = struct.unpack("<I", data[slice_off:slice_off + 4])
print(f"# slice_off={slice_off:#x} magic={magic:#x}")
ncmds, = struct.unpack("<I", data[slice_off + 16: slice_off + 20])
p = slice_off + 32
segs = []
for _ in range(ncmds):
    cmd, cmdsize = struct.unpack("<II", data[p:p + 8])
    if cmd == 0x19:  # LC_SEGMENT_64
        segname = data[p + 8:p + 24].rstrip(b"\0").decode()
        vm, sz, fo, fs = struct.unpack("<QQQQ", data[p + 24:p + 56])
        segs.append((segname, vm, sz, fo, fs))
        print(f"# seg {segname} vm={vm:#x} size={sz:#x} fileoff={fo:#x} filesize={fs:#x}")
    p += cmdsize

def v2f(va):
    for name, vm, sz, fo, fs in segs:
        if vm <= va < vm + sz:
            return slice_off + fo + (va - vm)
    return None

foff = v2f(vmaddr)
print(f"# vmaddr {vmaddr:#x} -> file {foff:#x}")
md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
for insn in md.disasm(data[foff:foff + n], vmaddr):
    print(f"{insn.address:#08x}: {insn.mnemonic:<9} {insn.op_str}")
