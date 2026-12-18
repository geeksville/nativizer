#!/usr/bin/env python3
"""Symbolize fixed (module, offset) crash frames against Mach-O images with mac-experiment's symbolize.py.

    MLR_BIN_DIR=/path/to/dylibs ./sym.py

The bin dir defaults to the investigation's /tmp/lens/bin; the `frames` list below is that crash's (the
Len's Island SIGSEGV) — edit it for another. `tools/nms.sh symbolize` drives the same module on the device.
"""
import sys, os
sys.path.insert(0, os.environ.get("MACHLATOR_TOOLS", "/var/home/kevinh/development/games/nativizer/mac-experiment/tools"))
from symbolize import MachO, Elf, demangler

bin_dir = os.environ.get("MLR_BIN_DIR", "/tmp/lens/bin")
d = demangler()
bins = {
    "libmonobdwgc": MachO(os.path.join(bin_dir, "libmonobdwgc-2.0.dylib")),
    "UnityPlayer": MachO(os.path.join(bin_dir, "UnityPlayer.dylib")),
    "Len's Island": MachO(os.path.join(bin_dir, "Len's Island")),
}

# (module, offset) from the crash report
frames = [
    ("libmonobdwgc", 0x10f3c),   # #06
    ("libmonobdwgc", 0x197214),  # #07
    ("libmonobdwgc", 0x197134),  # #08
    ("libmonobdwgc", 0x167e08),  # x20+0x28
    ("libmonobdwgc", 0x2dbd70),  # x20+0x38
    ("libmonobdwgc", 0x12aac),   # x21+0x38
    ("UnityPlayer", 0x627b60),   # #09
    ("UnityPlayer", 0x616684),   # #10
    ("UnityPlayer", 0x61655c),   # #11
    ("UnityPlayer", 0x667394),   # #12
    ("UnityPlayer", 0x609d68),   # #13
    ("UnityPlayer", 0x60a198),   # #14
    ("UnityPlayer", 0x453010),   # #15
    ("UnityPlayer", 0x452c2c),   # #16
    ("UnityPlayer", 0x4538f0),   # #17
    ("UnityPlayer", 0x59bad4),   # #18
    ("UnityPlayer", 0xddac),     # #19
]

for name, off in frames:
    m = bins.get(name)
    if m is None:
        print(f"{name}+{off:#x} -> (no binary)")
        continue
    print(f"{name}+{off:#x} -> {d(m.lookup(off))}")
