#!/usr/bin/env python3
"""Valheim dark-ground probe: reads a Machlator rtdump (+ optional probe file) and
reports the main-light shadow/visibility mask (0x10000c9a) and how the passes
around it change the HDR scene colour (0x10000c92).

Evidence it answered (2026-12-21, odin3, Valheim 892970 macOS depot under
machlator-dev 0.5.47 on Adreno 830): doc/bug-reports/valheim-bug.md
  - frame f3433 (`machlator_rtdump_f3433_ground`):
      pass#87 fs:45088b2ede7b -> 0x10000c9a = main-light visibility mask,
      74 % of the frame at the 0.2 floor (histogram below);
      pass#88 fs:f05a2544a384 adds the sun light proportional to it;
      pass#108 fs:7dd49bb213f9 lowers the HDR scene colour again.
Usage:
  valheim-ground-probe.py RTDUMP_DIR [--probe PROBE_TXT]
"""
import os
import struct
import sys

import numpy as np

HEADER = struct.Struct("<4s13IQQ184s")


def load(path):
    data = open(path, "rb").read()
    (_magic, _ver, hbytes, fmt, w, h, texel, flags, sw, sh, _mip, _layer,
     pss, _index, _seq, _tex_id, what) = HEADER.unpack_from(data, 0)
    raw = data[hbytes:hbytes + w * h * texel]
    name = what.split(b"\0")[0].decode(errors="replace")
    if fmt == 37:                      # R8G8B8A8_UNORM
        a = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 4).astype(np.float32) / 255.0
    elif fmt == 50:                    # B8G8R8A8_SRGB
        u = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 4).astype(np.float32) / 255.0
        c = u[..., [2, 1, 0, 3]]
        lin = np.where(c[..., :3] <= 0.04045, c[..., :3] / 12.92,
                       ((c[..., :3] + 0.055) / 1.055) ** 2.4)
        a = np.concatenate([lin, c[..., 3:4]], axis=-1)
    elif fmt == 97:                    # R16G16B16A16_SFLOAT
        a = np.frombuffer(raw, dtype=np.float16).reshape(h, w, 4).astype(np.float32)
    elif fmt == 83:                    # R16G16_SFLOAT
        a = np.frombuffer(raw, dtype=np.float16).reshape(h, w, 2).astype(np.float32)
    elif fmt == 64:                    # A2B10G10R10_UNORM_PACK32
        v = np.frombuffer(raw, dtype=np.uint32).reshape(h, w)
        a = np.stack([(v & 0x3FF) / 1023.0, ((v >> 10) & 0x3FF) / 1023.0,
                      ((v >> 20) & 0x3FF) / 1023.0, ((v >> 30) & 0x3) / 3.0], -1)
    else:
        return None
    return {"idx": os.path.basename(path)[:3], "pass": pss, "fmt": fmt, "w": w, "h": h,
            "sw": sw, "sh": sh, "texel": texel, "flags": flags, "name": name, "a": a}


def sample(img, x, y):
    """Sample a full-resolution source pixel (the dump is halved by 2)."""
    if img["sw"] == 2 * img["w"]:
        x, y = x // 2, y // 2
    elif img["sw"] != img["w"]:
        x, y = int(x * img["w"] / img["sw"]), int(y * img["h"] / img["sh"])
    x = min(max(x, 0), img["w"] - 1)
    y = min(max(y, 0), img["h"] - 1)
    return img["a"][y, x]


def main():
    d = sys.argv[1]
    files = {}
    for fn in sorted(os.listdir(d)):
        if fn.endswith(".mrt"):
            im = load(os.path.join(d, fn))
            if im:
                files[fn[:3]] = im
    by_pass = {}
    for im in files.values():
        by_pass.setdefault(im["pass"], []).append(im)

    def find(prefix):
        return files.get(prefix)

    vis = find("006") or find("010")          # pass#87/160: 0x10000c9a, R8G8B8A8
    scene = find("007")                       # pass#88: HDR after sun
    before = find("005")                      # pass#85: HDR before sun
    after108 = find("021")                    # pass#108: HDR after pass 108

    if vis is not None:
        v = vis["a"][..., 0]
        h = {round(float(k), 1): int(c) for k, c in
             zip(*np.unique(np.round(v, 1), return_counts=True))}
        floor_frac = float((v <= 0.25).mean()) * 100.0
        lit_frac = float((v > 0.9).mean()) * 100.0
        print(f"vis  0x10000c9a (pass#{vis['pass']}): floor<=0.25 {floor_frac:.1f}%  "
              f">0.9 {lit_frac:.1f}%  mean {float(v.mean()):.3f}")
        print("vis histogram:", h)

    pts = {"sky_TR": (1250, 57), "hill_mid": (854, 199), "tree_TL": (285, 114),
           "grass_midL": (142, 427), "grass_botC": (711, 669), "grass_botR": (1209, 683),
           "thatch": (398, 398), "cloak": (669, 498), "grass_front2": (500, 700)}
    print("\npoint        vis     HDR-before-sun (pass#85)      after-sun (pass#88)        "
          "after-pass108  final(backbuffer)")
    final = None
    for im in files.values():
        if im["fmt"] == 50 and im["pass"] in (143,):
            final = im
    for name, (x, y) in pts.items():
        row = [f"{name:12s}"]
        if vis is not None:
            row.append(f"{sample(vis, x, y)[0]:.3f}")
        for im in (before, scene, after108, final):
            if im is None:
                row.append("-")
            else:
                c = sample(im, x, y)[:3]
                row.append("(" + ",".join(f"{float(k):.4f}" for k in c) + ")")
        print("  ".join(row))


if __name__ == "__main__":
    main()
