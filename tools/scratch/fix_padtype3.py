"""Replace the R1 pad-type block in steam_bridge.cpp with the widened version (logs all client calls)."""
path = "runtime/frameworks/steam_bridge.cpp"
s = open(path).read()
start_marker = "// --- The controller type the game is told"
end_marker = "// --- steamclient.dylib's exports ---"
i, j = s.index(start_marker), s.index(end_marker)
block = open("/tmp/pad_wrap3.cpp.txt").read()
s = s[:i] + block + s[j:]
assert "wrap_client_vtable(out)" in s, "the sc_create_interface call was lost"
open(path, "w").write(s)
print("widened block written")
