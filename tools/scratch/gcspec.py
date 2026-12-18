"""Which controller types does No Man's Sky know? (spec files + gainput HID parsers + identity strings)"""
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
cstr = []
for _ in range(ncmds):
    cmd, cmdsize = struct.unpack("<II", f.read(8))
    body = f.read(cmdsize - 8)
    if cmd == 0x19:
        nsects = struct.unpack("<I", body[56:60])[0]
        for i in range(nsects):
            o = 64 + i * 80
            sn = body[o:o + 16].split(b"\0")[0].decode("latin1")
            addr, size, foff = struct.unpack("<QQI", body[o + 32:o + 52])
            if sn == "__cstring":
                cstr.append((slice_off + foff, size))

blob = b""
for off, size in cstr:
    f.seek(off)
    blob += f.read(size)
strings = [n.decode("latin1") for n in blob.split(b"\0") if n]

GROUPS = {
    "TkControllerSpec / device metadata": ("TkControllerSpec", "Metadata/Input/Devices"),
    "gainput HID parsers": ("hidparsers", "HIDParser"),
    "glyph": ("Glyph", "glyph"),
    "Steam input": ("SteamInput", "ControllerType", "InputType", "GetGlyph", "ActionOrigin"),
    "GameController": ("GameController", "GCController"),
    "identity-ish": ("Vendor", "Product", "VID_", "PID_", "usb", "USB", "0657", "0x054c", "0x045e"),
}
for title, keys in GROUPS.items():
    hits = sorted({s for s in strings if any(k in s for k in keys)})
    print(f"=== {title} ({len(hits)}) ===")
    for h in hits[:40]:
        print("  ", h)
