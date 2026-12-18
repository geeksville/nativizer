#!/usr/bin/env python3
"""Read a mapped address out of an ELF core dump (the Len's Island / Machlator investigation).

    MLR_CORE=/path/to/some.core ./readcore.py 0xffff8d352000 0x100

Prints the bytes as qwords. `read(va, n)` is the API disarm.py / extract.py import; the core path comes
from $MLR_CORE (the original run's core is not in the repo — a 1.8 GB coredump belongs in artifacts/).
For the general case (any core, any layout) see tools/core-dump-map.py.
"""
import os, struct, sys

CORE = os.environ.get("MLR_CORE", "/tmp/lens/core/mlr-lens.core")

# parse program headers
with open(CORE, "rb") as f:
    f.seek(0)
    e_phoff = struct.unpack_from("<Q", f.read(0x40), 0x20)[0]
    f.read  # noop
    f.seek(0x36)
    e_phentsize = struct.unpack("<H", f.read(2))[0]
    f.seek(0x38)
    e_phnum = struct.unpack("<H", f.read(2))[0]
    segs = []
    f.seek(e_phoff)
    for _ in range(e_phnum):
        ph = f.read(e_phentsize)
        p_type, p_flags = struct.unpack_from("<II", ph, 0)
        p_offset, p_vaddr = struct.unpack_from("<QQ", ph, 8)
        p_filesz, p_memsz = struct.unpack_from("<QQ", ph, 0x20)
        if p_type == 1:  # PT_LOAD
            segs.append((p_vaddr, p_memsz, p_filesz, p_offset))

def read(va, n):
    for p_vaddr, p_memsz, p_filesz, p_offset in segs:
        if p_vaddr <= va < p_vaddr + p_memsz:
            out = bytearray()
            cur = va
            while len(out) < n and cur < p_vaddr + p_memsz:
                end = min(p_vaddr + p_filesz, p_vaddr + p_memsz)
                if cur < end:
                    with open(CORE, "rb") as f:
                        f.seek(p_offset + (cur - p_vaddr))
                        chunk = f.read(min(n - len(out), end - cur))
                    out += chunk
                    cur += len(chunk)
                else:
                    out += b"\x00" * min(n - len(out), p_vaddr + p_memsz - cur)
                    cur = p_vaddr + p_memsz
            return bytes(out)
    return None

if __name__ == "__main__":
    va = int(sys.argv[1], 0)
    n = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x100
    for arg in sys.argv[3:]:
        if arg.startswith("--qwords"):
            pass
    data = read(va, n)
    if data is None:
        print(f"{va:#x}: not mapped")
        sys.exit(0)
    # print as qwords
    for i in range(0, len(data) - 7, 8):
        v = struct.unpack_from("<Q", data, i)[0]
        print(f"{va+i:#014x}: {v:#018x}  {v}")
