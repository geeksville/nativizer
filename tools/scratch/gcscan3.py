"""List the controller-related undefined imports of No Man's Sky's arm64 slice.

Same parsing technique as tools/symbolize.py (each load command is read as one blob, so field
sizes cannot desync)."""
import struct

PATH = "/run/media/armada/sd512/steamapps/common/No Man's Sky/No Man's Sky.app/Contents/MacOS/No Man's Sky"
ARM64 = 0x0100000C
MH_MAGIC_64 = 0xFEEDFACF
LC_SYMTAB = 0x2
LC_SEGMENT_64 = 0x19

f = open(PATH, "rb")
slice_off = 0
if struct.unpack(">I", f.read(4))[0] == 0xCAFEBABE:
    for _ in range(struct.unpack(">I", f.read(4))[0]):
        cputype, _sub, off, _size, _align = struct.unpack(">iiIII", f.read(20))
        if cputype == ARM64:
            slice_off = off

f.seek(slice_off)
magic, _ct, _cs, _ft, ncmds, _sc, _fl, _rs = struct.unpack("<IiiIIIII", f.read(32))
assert magic == MH_MAGIC_64, hex(magic)
f.seek(slice_off + 32)

symtab = None
sects = []
for _ in range(ncmds):
    cmd, cmdsize = struct.unpack("<II", f.read(8))
    body = f.read(cmdsize - 8)
    if cmd == LC_SYMTAB:
        symtab = struct.unpack("<IIII", body[:16])
    elif cmd == LC_SEGMENT_64:
        nsects = struct.unpack("<I", body[56:60])[0]
        for i in range(nsects):
            o = 64 + i * 80
            sn = body[o:o + 16].split(b"\0")[0].decode("latin1")
            sg = body[o + 16:o + 32].split(b"\0")[0].decode("latin1")
            addr, size, foff = struct.unpack("<QQI", body[o + 32:o + 52])
            sects.append((sg, sn, slice_off + foff, size))

print("=== a few sections (sanity) ===")
for sg, sn, off, size in sects[:6]:
    print(f"  {sg},{sn} off={off} size={size}")

symoff, nsyms, stroff, strsize = symtab
f.seek(slice_off + stroff)
strings = f.read(strsize)
f.seek(slice_off + symoff)
raw = f.read(nsyms * 16)
print(f"=== symtab: {nsyms} entries, slice at {slice_off} ===")

KEYS = ("GC", "SteamInput", "SteamController", "HID", "GameController")
undef = set()
for k in range(nsyms):
    strx, typ, _sect, _desc, val = struct.unpack_from("<IBBhQ", raw, k * 16)
    if val or (typ & 0x0E) != 0:
        continue
    end = strings.find(b"\0", strx)
    nm = strings[strx:end].decode("utf-8", "replace")
    if any(key in nm for key in KEYS):
        undef.add(nm)
print(f"=== undefined imports matching GC/HID/SteamInput ({len(undef)}) ===")
for u in sorted(undef):
    print("  ", u)

# --- the game's own strings: what does it ask Steam/GameController for? ---
KEYS2 = (b"ControllerType", b"InputType", b"SteamInput", b"glyph", b"Glyph", b"DualSense", b"DualShock",
         b"Xbox", b"PlayStation", b"Switch", b"productCategory", b"GenerateInput", b"GetGlyph")
for sg, sn, off, size in sects:
    if sn != "__cstring":
        continue
    f.seek(off)
    blob = f.read(size)
    hits = sorted({n.decode("latin1") for n in blob.split(b"\0") if n and any(k in n for k in KEYS2)})
    print(f"=== __cstring hits ({len(hits)}) ===")
    for h in hits[:60]:
        print("  ", h)
