import sys


def strip(path, target, out):
    lines = open(path, encoding="utf-8", errors="surrogateescape").read().split("\n")
    hdr = f"diff --git a/{target} b/{target}"
    try:
        start = lines.index(hdr)
    except ValueError:
        sys.exit(f"strip_patch.py: header not found for {target} in {path}")
    end = start + 1
    while end < len(lines):
        line = lines[end]
        if line.startswith("diff --git ") or line.startswith("-- "):
            break
        end += 1
    del lines[start:end]
    open(out, "w", encoding="utf-8", errors="surrogateescape").write("\n".join(lines))


strip(sys.argv[1], sys.argv[2], sys.argv[3])
