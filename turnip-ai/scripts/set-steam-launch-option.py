#!/usr/bin/env python3
"""Set (or clear) a per-game Steam launch option in localconfig.vdf.

Steam must be CLOSED — it rewrites localconfig.vdf on exit and would clobber an
edit made while it runs. Only the apps.<appid>.LaunchOptions value is changed;
the rest of the file is preserved byte-for-byte.

  set-steam-launch-option.py <appid> "<launch option string>"
  set-steam-launch-option.py <appid> --show      # print current value
  set-steam-launch-option.py <appid> --clear     # remove the LaunchOptions line

Env: STEAM_LOCALCONFIG overrides the file path (a SteamID is in the default path,
so it is never printed).
"""

import glob
import os
import pathlib
import re
import sys


def find_localconfig() -> str:
    explicit = os.environ.get("STEAM_LOCALCONFIG")
    if explicit:
        return explicit
    for pat in (
        "~/.steam/steam/userdata/*/config/localconfig.vdf",
        "~/.local/share/Steam/userdata/*/config/localconfig.vdf",
    ):
        hits = sorted(glob.glob(os.path.expanduser(pat)))
        if hits:
            return hits[0]
    sys.exit("localconfig.vdf not found (set STEAM_LOCALCONFIG)")


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    appid, arg = sys.argv[1], sys.argv[2]
    path = find_localconfig()
    lines = pathlib.Path(path).read_text().splitlines(keepends=True)

    key = f'"{appid}"'
    start = next((i for i, l in enumerate(lines) if l.strip() == key), None)
    if start is None:
        print(f"app {appid} not found (no per-app LaunchOptions entry)", file=sys.stderr)
        return 1

    pat = re.compile(r'^(\s*"LaunchOptions"\s+")(.*)("\s*\n)$')
    for j in range(start, len(lines)):
        m = pat.match(lines[j])
        if not m:
            continue
        cur = m.group(2)
        if arg == "--show":
            print(cur)
            return 0
        if arg == "--clear":
            del lines[j]
            print(f"removed LaunchOptions for {appid} (was: {cur})")
        else:
            lines[j] = m.group(1) + arg + m.group(3)
            print(f"before: {cur}")
            print(f"after : {arg}")
        pathlib.Path(path).write_text("".join(lines))
        print("wrote localconfig.vdf")
        return 0
    print(f"no LaunchOptions line in app {appid} block", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
