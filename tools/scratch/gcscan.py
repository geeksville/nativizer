"""Scan No Man's Sky's arm64 Mach-O for the controller APIs it uses.

- ObjC selectors in __objc_methname (what the game sends)
- undefined external symbols (what it links against: GCProductCategory*, SteamInput*, ...)
"""
import struct

PATH = "/run/media/armada/sd512/steamapps/common/No Man's Sky/No Man's Sky.app/Contents/MacOS/No Man's Sky"
f = open(PATH, "rb")

magic = struct.unpack(">I", f.read(4))[0]
slice_off = 0
if magic == 0xcafebabe:
    n = struct.unpack(">I", f.read(4))[0]
    for _ in range(n):
        ct, cs, off, sz, al = struct.unpack(">IIIII", f.read(20))
        if ct == 0x0100000c:  # CPU_TYPE_ARM64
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
        f.read(16)  # segname
        f.read(32)  # vmaddr, vmsize, fileoff, filesize
        f.read(16)  # maxprot, initprot, nsects, flags
        nsects = struct.unpack("<I", f.read(4))[0] if False else None
        # nsects was in the group above: re-read the whole header properly instead
        pos += cmdsize
        continue
    if cmd == 0x2:  # LC_SYMTAB
        symtab = struct.unpack("<IIII", f.read(16))
    pos += cmdsize

print("=== sections of interest ===")
for sg, sn, off, size, addr in sects:
    if sn in ("__objc_methname", "__objc_classname", "__objc_methtype", "__cstring"):
        print(f"  {sg},{sn}: off={off} size={size}")

KEYS = ("productcategory", "vendorname", "gamepad", "controller", "glyph", "buttoninput",
        "joystick", "dualsense", "dualshock", "xbox", "ps5", "playstation", "steamcontroller",
        "simd", "themo")

for sg, sn, off, size, addr in sects:
    if sn != "__objc_methname":
        continue
    f.seek(off)
    names = f.read(size).split(b"\0")
    hits = sorted({n.decode("latin1") for n in names if n and any(k.encode() in n.lower() for k in KEYS)})
    print(f"=== selectors in __objc_methname containing controller-ish words ({len(hits)}) ===")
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
