#!/usr/bin/env python3
"""Find where a string is referenced in a Mach-O arm64 slice and disassemble around it."""
import sys, struct
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

path, needle = sys.argv[1], sys.argv[2]
data = open(path, "rb").read()

slice_off = 0
if struct.unpack(">I", data[:4])[0] == 0xCAFEBABE:
    for i in range(struct.unpack(">I", data[4:8])[0]):
        ct, _, off, _, _ = struct.unpack(">iiIII", data[8 + i * 20: 8 + i * 20 + 20])
        if ct == 0x0100000C:
            slice_off = off
ncmds = struct.unpack("<I", data[slice_off + 16: slice_off + 20])[0]
p = slice_off + 32
segs = []
for _ in range(ncmds):
    cmd, cmdsize = struct.unpack("<II", data[p:p + 8])
    if cmd == 0x19:
        name = data[p + 8:p + 24].rstrip(b"\0").decode()
        vm, sz, fo, fs = struct.unpack("<QQQQ", data[p + 24:p + 56])
        segs.append((name, vm, sz, fo, fs))
        nsects = struct.unpack("<I", data[p + 64:p + 68])[0]
        sp = p + 72
        for _ in range(nsects):
            sname = data[sp:sp + 16].rstrip(b"\0").decode()
            saddr, ssize, soff = struct.unpack("<QQI", data[sp + 32:sp + 52])
            segs.append((name + "," + sname, saddr, ssize, soff, ssize))
            sp += 80
    p += cmdsize

def v2f(va):
    for _, vm, sz, fo, fs in segs:
        if vm <= va < vm + sz:
            return fo + (va - vm)
    return None

# locate the string
idx = data.find(needle.encode())
if idx < 0:
    sys.exit("string not found")
# map file offset -> vmaddr
sva = None
for name, vm, sz, fo, fs in segs:
    if fo <= idx < fo + fs:
        sva = vm + (idx - fo)
print(f"# string at file {idx:#x} vmaddr {sva:#x}: {needle!r}")

# __text
text = next(s for s in segs if s[0].endswith(",__text"))
tvm, tsz, tfo = text[1], text[2], text[3]
tdata = data[tfo:tfo + tsz]
md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)

# scan for adrp/add pairs that resolve to sva
insns = list(md.disasm(tdata, tvm))
refs = []
for i, ins in enumerate(insns):
    if ins.mnemonic == "adr":
        try:
            tgt = ins.address + int(ins.op_str.split(",")[1].strip().lstrip("#"), 16)
        except Exception:
            continue
        if tgt == sva:
            refs.append(ins.address)
        continue
    if ins.mnemonic != "adrp":
        continue
    try:
        page = int(ins.op_str.split(",")[1].strip().lstrip("#"), 16)
    except Exception:
        continue
    # look ahead up to 3 insns for an add with a register==adrp dest
    dst = ins.op_str.split(",")[0].strip()
    for j in range(i + 1, min(i + 4, len(insns))):
        nx = insns[j]
        if nx.mnemonic == "add":
            a = [x.strip() for x in nx.op_str.split(",")]
            if len(a) == 3 and a[0] == dst and a[1] == dst and a[2].startswith("#"):
                addr = page + int(a[2][1:], 16)
                if addr == sva:
                    refs.append(ins.address)
        if nx.mnemonic not in ("add", "mov") and not nx.op_str.startswith(dst):
            break
print(f"# references: {[hex(r) for r in refs]}")
for r in refs:
    print(f"# ---- around {r:#x} ----")
    f = v2f(r)
    start = max(tfo, f - 0x60)
    for ins in md.disasm(data[start:start + 0xC0], tvm + (start - tfo)):
        print(f"{ins.address:#x}: {ins.mnemonic:<10} {ins.op_str}")
    print()
