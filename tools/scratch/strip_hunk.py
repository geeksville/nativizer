import sys

# strip_hunk.py <patch> <target-file> <comma-separated 1-based hunk numbers to KEEP> <out>
patch, target, keep, out = sys.argv[1], sys.argv[2], {int(x) for x in sys.argv[3].split(",")}, sys.argv[4]
lines = open(patch, encoding="utf-8", errors="surrogateescape").read().split("\n")
res = []
i = 0
in_file = False
hunk_no = 0
while i < len(lines):
    line = lines[i]
    if line.startswith("diff --git "):
        in_file = (line == f"diff --git a/{target} b/{target}")
        hunk_no = 0
        res.append(line)
        i += 1
        continue
    if in_file and line.startswith("@@"):
        hunk_no += 1
        if hunk_no not in keep:
            i += 1
            while i < len(lines) and not (lines[i].startswith("@@") or lines[i].startswith("diff --git ")
                                          or lines[i].startswith("-- ")):
                i += 1
            continue
    res.append(line)
    i += 1
open(out, "w", encoding="utf-8", errors="surrogateescape").write("\n".join(res))
