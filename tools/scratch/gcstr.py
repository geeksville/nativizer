"""Do NMS's own strings contain Steam's glyph paths / style names? (Who loads controller_base/*.png)"""
import struct

PATH = "/run/media/armada/sd512/steamapps/common/No Man's Sky/No Man's Sky.app/Contents/MacOS/No Man's Sky"
f = open(PATH, "rb")
slice_off = 0
if struct.unpack(">I", f.read(4))[0] == 0xCAFEBABE:
    for _ in range(struct.unpack(">I", f.read(4))[0]):
        cputype, _s, off, _z, _a = struct.unpack(">iiIII", f.read(20))
        if cputype == 0x0100000C:
            slice_off = off
f.seek(slice_off)
magic, _ct, _cs, _ft, ncmds, _sc, _fl, _rs = struct.unpack("<IiiIIIII", f.read(32))
f.seek(slice_off + 32)
blobs = []
for _ in range(ncmds):
    cmd, cmdsize = struct.unpack("<II", f.read(8))
    body = f.read(cmdsize - 8)
    if cmd == 0x19:
        nsects = struct.unpack("<I", body[56:60])[0]
        for i in range(nsects):
            o = 64 + i * 80
            sn = body[o:o + 16].split(b"\0")[0].decode("latin1")
            addr, size, foff = struct.unpack("<QQI", body[o + 32:o + 52])
            if sn in ("__cstring", "__objc_methname", "__objc_classname", "__objc_methtype"):
                blobs.append((sn, slice_off + foff, size))

KEYS = [b"knockout", b"controller_base", b"shared_button", b"sd_l1", b"_sm.png", b"images/api",
        b"Glyph", b"glyph", b"controller_", b".vdf", b"DualSense", b"SteamInput", b"InputType"]
for sn, off, size in blobs:
    f.seek(off)
    strings = [s.decode("latin1", "replace") for s in f.read(size).split(b"\0") if s]
    for k in KEYS:
        hits = sorted({s for s in strings if k.decode() in s})
        if hits:
            print(f"[{sn}] {k.decode()!r}: {hits[:6]}")
