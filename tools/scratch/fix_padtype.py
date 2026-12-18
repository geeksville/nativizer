"""R1 fix (mac-experiment): make ISteamInput::GetInputTypeForHandle answer a type a game has glyphs for.

Inserts the wrapper into runtime/frameworks/steam_bridge.cpp and calls it from sc_create_interface for every
SteamClient the game gets. The real type is logged once; MACHLATOR_CONTROLLER_TYPE=xboxone|... overrides it.
"""
path = "runtime/frameworks/steam_bridge.cpp"
s = open(path).read()
block = open("/tmp/pad_wrap.cpp.txt").read()

anchor = "// --- steamclient.dylib's exports ---"
assert s.count(anchor) == 1, "steamclient.dylib exports anchor moved"
s = s.replace(anchor, block + anchor, 1)

old = """    MLR_LOGI(kTag, "Steam: CreateInterface(%s) -> %p", version ? version : "<null>", out);
    if (out && version && std::strncmp(version, "SteamClient", 11) == 0) {
        std::call_once(g_probe_once, [out] { probe_client_state(out); });
    }"""
new = """    MLR_LOGI(kTag, "Steam: CreateInterface(%s) -> %p", version ? version : "<null>", out);
    if (out && version && std::strncmp(version, "SteamClient", 11) == 0) {
        std::call_once(g_probe_once, [out] { probe_client_state(out); });
        // The game's controller type is asked of the ISteamInput this client hands out (see above).
        wrap_client_vtable(out);
    }"""
assert s.count(old) == 1, "sc_create_interface shape changed"
s = s.replace(old, new, 1)
open(path, "w").write(s)
print("R1 wrapper written:", path)
