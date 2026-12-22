#!/usr/bin/env python3
"""Show/set/restore an app LaunchOptions in localconfig.vdf. Prints no account data."""
import glob, os, re, shutil, sys

APP = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] != "show" else "2570210"
files = glob.glob("/var/home/armada/.steam/steam/userdata/*/config/localconfig.vdf")
if not files:
    sys.exit("localconfig.vdf not found")
path, bak = files[0], "/var/home/armada/eden-diag/localconfig.vdf.bak"
lines = open(path).read().split(chr(10))
key = re.compile(r"^(\t+)\"" + APP + r"\"\s*$")
idx = indent = None
for i, l in enumerate(lines):
    m = key.match(l)
    if m and i + 1 < len(lines) and lines[i + 1].strip() == "{":
        idx, indent = i, len(m.group(1)); break
if idx is None:
    sys.exit("app block not found for " + APP)
end = None
for j in range(idx + 1, len(lines)):
    if lines[j].strip() == "}" and (len(lines[j]) - len(lines[j].lstrip(chr(9)))) == indent:
        end = j; break
if end is None:
    sys.exit("block end not found")
cmd = sys.argv[1] if len(sys.argv) > 1 else "show"
if cmd == "show":
    for j in range(idx, end + 1):
        if "LaunchOptions" in lines[j]:
            print("current LaunchOptions (masked):", re.sub(r"[0-9]{6,}", "<n>", lines[j].strip())[:160])
    sys.exit(0)
if not os.path.exists(bak):
    shutil.copy2(path, bak); print("backup written:", bak)
if cmd == "set":
    value = sys.argv[3]
    hit = False
    for j in range(idx, end + 1):
        if "LaunchOptions" in lines[j]:
            tabs = lines[j][:len(lines[j]) - len(lines[j].lstrip(chr(9)))]
            lines[j] = tabs + chr(34) + "LaunchOptions" + chr(34) + chr(9) + chr(9) + chr(34) + value + chr(34)
            hit = True
    if not hit:
        lines.insert(idx + 2, chr(9) * (indent + 1) + chr(34) + "LaunchOptions" + chr(34) + chr(9) + chr(9) + chr(34) + value + chr(34))
    open(path, "w").write(chr(10).join(lines)); print("set for", APP)
elif cmd == "restore":
    shutil.copy2(bak, path); print("restored from backup")
