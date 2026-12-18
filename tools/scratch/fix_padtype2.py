"""R1 fix (mac-experiment): answer a controller type the game has glyphs for (auto: Deck -> XboxOne)."""
path = "runtime/frameworks/steam_bridge.cpp"
s = open(path).read()
block = open("/tmp/pad_wrap2.cpp.txt").read()

anchor = "// --- steamclient.dylib's exports ---"
assert s.count(anchor) == 1, "steamclient.dylib exports anchor moved"
s = s.replace(anchor, block + anchor, 1)

old = """    if (out && version && std::strncmp(version, "SteamClient", 11) == 0) {
        std::call_once(g_probe_once, [out] { probe_client_state(out); });
    }"""
new = """    if (out && version && std::strncmp(version, "SteamClient", 11) == 0) {
        std::call_once(g_probe_once, [out] { probe_client_state(out); });
        // The controller type the game reads is asked of the ISteamInput this client hands out (see above).
        wrap_client_vtable(out);
    }"""
assert s.count(old) == 1, "sc_create_interface shape changed"
s = s.replace(old, new, 1)
open(path, "w").write(s)
print("R1 wrapper written:", path)
