"""Read MACHLATOR_SWAP_CLEAR once (env_flag), not per colour attachment of every swapchain pass."""
path = "runtime/graphics/metal/metal_runtime_core_state.inl"
s = open(path).read()
anchor = 'const bool g_no_blend = env_flag("MACHLATOR_NO_BLEND");\n'
assert s.count(anchor) == 1
s = s.replace(
    anchor,
    anchor
    + "// MACHLATOR_SWAP_CLEAR=magenta (diagnostic, 2026-12-17): the swapchain pass's clear is forced magenta. Read once,\n"
      "// not per attachment - it is read for every colour attachment of every swapchain pass otherwise.\n"
      'const bool g_swap_clear_magenta = env_flag("MACHLATOR_SWAP_CLEAR");\n',
    1,
)
open(path, "w").write(s)

path = "runtime/graphics/metal/metal_runtime_rec_render_encoder.inl"
s = open(path).read()
old = (
    '            const char* swap_clear = std::getenv("MACHLATOR_SWAP_CLEAR");\n'
    "            if (enc->is_swapchain_pass && swap_clear && *swap_clear && std::strcmp(swap_clear, \"0\") != 0) {\n"
)
assert s.count(old) == 1, s.count(old)
new = "            if (enc->is_swapchain_pass && g_swap_clear_magenta) {  // read once (metal_runtime_core_state.inl)\n"
open(path, "w").write(s.replace(old, new, 1))
print("swap clear read once")
