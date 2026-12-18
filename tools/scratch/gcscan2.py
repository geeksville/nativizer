"""Scan No Man's Sky's arm64 Mach-O for the controller APIs it uses."""
import struct

PATH = "/run/media/armada/sd512/steamapps/common/No Man's Sky/No Man's Sky.app/Contents/MacOS/No Man's Sky"
f = open(PATH, "rb")

magic = struct.unpack(">I", f.read(4))[0]
slice_off = 0
if magic == 0xcafebabe:
    n = struct.unpack(">I", f.read(4))[0]
    for _ in range(n):
        ct, cs, off, sz, al = struct.unpack(">IIIII", f.read(20))
        if ct == 0x0100000c:
            slice_off = off
            break

f.seek(slice_off)
cputype, cpusub, ftype, ncmds, sizeofcmds, flags, reserved = struct.unpack("<IiiIIII", f.read(28))

pos = 32
sects = []
symtab = None
for _ in range(ncmds):
    f.seek(slice_off + pos)
    cmd, cmdsize = struct.unpack("<II", f.read(8))
    if cmd == 0x19:  # LC_SEGMENT_64
        f.read(16)                                   # segname
        f.read(32)                                   # vmaddr, vmsize, fileoff, filesize
        maxprot, initprot, nsects, segflags = struct.unpack("<IIII", f.read(16))
        for _ in range(nsects):
            sn = f.read(16).split(b"\0")[0].decode("latin1")
            sg = f.read(16).split(b"\0")[0].decode("latin1")
            addr, size, off = struct.unpack("<QQI", f.read(20))
            f.read(60)                               # align, reloff, nreloc, flags, r1, r2, r3 (+pad)
            sects.append((sg, sn, slice_off + off, size))
    elif cmd == 0x2:  # LC_SYMTAB
        symtab = struct.unpack("<IIII", f.read(16))
    pos += cmdsize

print("=== sections of interest ===")
for sg, sn, off, size in sects:
    if sn in ("__objc_methname", "__objc_classname", "__objc_methtype", "__cstring"):
        print(f"  {sg},{sn}: off={off} size={size}")

KEYS = ("productcategory", "vendorname", "gamepad", "controller", "glyph", "buttoninput",
        "dualsense", "dualshock", "xbox", "steamcontroller", "themo", "usb")
for sg, sn, off, size in sects:
    if sn != "__objc_methname":
        continue
    f.seek(off)
    names = f.read(size).split(b"\0")
    hits = sorted({n.decode("latin1") for n in names if n and any(k.encode() in n.lower() for k in KEYS)})
    print(f"=== selectors with controller-ish words ({len(hits)}) ===")
    for h in hits:
        print("  ", h)

symoff, nsyms, stroff, strsize = symtab
f.seek(slice_off + stroff)
strtab = f.read(strsize)
f.seek(slice_off + symoff)
syms = f.read(nsyms * 16)
undef = set()
for i in range(nsyms):
    n_strx, n_type, n_sect, n_desc, n_value = struct.unpack_from("<IBBHQ", syms, i * 16)
    if (n_type & 0x0E) != 0:
        continue
    nm = strtab[n_strx:].split(b"\0")[0].decode("latin1", "replace")
    if any(k in nm for k in ("GC", "SteamInput", "SteamController", "HID", "GameController")):
        undef.add(nm)
print(f"=== undefined imports matching GC/HID/SteamInput ({len(undef)}) ===")
for u in sorted(undef):
    print("  ", u)
