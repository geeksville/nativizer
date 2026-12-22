#!/usr/bin/env python3
"""Add a non-Steam shortcut for the repro to shortcuts.vdf (binary VDF)."""
import glob, os, shutil, struct, sys, zlib

EXE = "/var/home/armada/steam-repro.sh"
NAME = "freedreno tc repro"
STARTDIR = "/var/home/armada"

d = glob.glob("/var/home/armada/.steam/steam/userdata/*/config")
if not d:
    sys.exit("config dir not found")
path = os.path.join(d[0], "shortcuts.vdf")
appid = (zlib.crc32((chr(34) + EXE + chr(34)).encode() + NAME.encode()) | 0x80000000) & 0xFFFFFFFF

if os.path.exists(path):
    bak = "/var/home/armada/eden-diag/shortcuts.vdf.bak"
    if not os.path.exists(bak):
        shutil.copy2(path, bak)
        print("backed up existing shortcuts.vdf")
    print("existing size:", os.path.getsize(path))
else:
    print("no shortcuts.vdf yet (will create)")

def s(v):
    return b"\x01" + v.encode() + b"\x00"
def i32(v):
    return b"\x02" + struct.pack("<i", v if v < 2**31 else v - 2**32)
def obj(k):
    return b"\x00" + k.encode() + b"\x00"
def end():
    return b"\x08"

entry = obj(str(appid))
entry += s("appid") + i32(appid)
entry += s("AppName") + s(NAME)
entry += s("Exe") + s(EXE)
entry += s("StartDir") + s(STARTDIR)
entry += s("icon") + s("")
entry += s("ShortcutPath") + s("")
entry += s("LaunchOptions") + s("")
entry += i32(0) and b""
entry += s("IsHidden") + i32(0)
entry += s("AllowDesktopConfig") + i32(1)
entry += s("AllowOverlay") + i32(1)
entry += s("OpenVR") + i32(0)
entry += s("Devkit") + i32(0)
entry += s("DevkitGameID") + s("")
entry += s("DevkitOverrideAppID") + i32(0)
entry += s("LastPlayTime") + i32(0)
entry += s("FlatpakAppID") + s("")
entry += obj("tags") + end()
entry += end()

data = b"\x00shortcuts\x00" + entry + end()
open(path, "wb").write(data)
print("wrote", path, "size", len(data), "appid", appid)
