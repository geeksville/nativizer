"""R1: hand -[GCController productCategory] the same object the _GCProductCategory* constant resolves to.

On a Mac the category is the GameController framework's own constant object, and a game may compare it by
pointer. Machlator bound _GCProductCategoryXboxOne to one string object (register_host_library_symbol) while
-productCategory returned a second, different string: the comparison failed and No Man's Sky's controller UI
drew its "missing glyph" placeholder (!) for every button label. The registry block lives in
/tmp/gc_registry.cpp.txt.
"""
path = "runtime/frameworks/frameworks_core.cpp"
s = open(path).read()


def sub1(old, new):
    global s
    assert s.count(old) == 1, f"expected 1 occurrence, got {s.count(old)}: {old[:80]!r}"
    s = s.replace(old, new, 1)


gc_anchor = "// --- GameController.framework: one virtual controller fed by the Android on-screen pad ---\n"
sub1(gc_anchor, open("/tmp/gc_registry.cpp.txt").read() + gc_anchor)

sub1(
    """    auto reg_cf_new_str = [&](const char* lib, const char* sym, const char* text) {
        auto** slot = new void*(make_nsstring(text));
        resolver.register_host_library_symbol(lib, sym, slot);
    };""",
    """    auto reg_cf_new_str = [&](const char* lib, const char* sym, const char* text) {
        void* obj = make_nsstring(text);
        auto** slot = new void*(obj);
        // A GameController category constant: -productCategory answers this same object (gc_category_constant), so a
        // game that compares the category by pointer matches, as it does on a Mac.
        if (std::strncmp(sym, "_GCProductCategory", 18) == 0) note_gc_category_constant(text, obj);
        resolver.register_host_library_symbol(lib, sym, slot);
    };""",
)

sub1(
    '    reg_cf_new_str("GameController", "_GCProductCategoryXboxOne", "Xbox One");\n',
    '    reg_cf_new_str("GameController", "_GCProductCategoryXboxOne", "Xbox One");\n'
    '    reg_cf_new_str("GameController", "_GCProductCategoryMouse", "Mouse");\n'
    '    reg_cf_new_str("GameController", "_GCProductCategoryKeyboard", "Keyboard");\n',
)

sub1(
    """    objc::register_method(cls_ctrl, "productCategory", reinterpret_cast<IMP>(+[](GCControllerObj*, objc::SEL) -> void* {
        static void* s_cat = make_nsstring("Xbox One");  // == GCProductCategoryXboxOne
        return s_cat;
    }));""",
    """    objc::register_method(cls_ctrl, "productCategory", reinterpret_cast<IMP>(+[](GCControllerObj*, objc::SEL) -> void* {
        // The framework's own constant object, not a fresh string: a game may compare the category by pointer
        // (gc_category_constant; register_framework_shims binds _GCProductCategoryXboxOne to it). A string is answered
        // only if this is asked before those shims have run.
        static void* const s_fallback = make_nsstring("Xbox One");
        void* cat = gc_category_constant("Xbox One");
        if (log_first_time("mlr-gc-controller-category")) {
            MLR_LOGI(kTag, "GCController -productCategory: \\"Xbox One\\" (%s the framework constant %p)",
                     cat ? "is" : "is NOT", cat);
        }
        return cat ? cat : s_fallback;
    }));""",
)
sub1(
    """        objc::register_method(cls_mouse, "productCategory", reinterpret_cast<IMP>(+[](GCMouseObj*, objc::SEL) -> void* {
            static void* s_cat = make_nsstring("Mouse");  // == GCProductCategoryMouse
            return s_cat;
        }));""",
    """        objc::register_method(cls_mouse, "productCategory", reinterpret_cast<IMP>(+[](GCMouseObj*, objc::SEL) -> void* {
            static void* const s_fallback = make_nsstring("Mouse");
            void* cat = gc_category_constant("Mouse");
            return cat ? cat : s_fallback;  // the framework constant (== GCProductCategoryMouse)
        }));""",
)
sub1(
    """        objc::register_method(cls_kb, "productCategory", reinterpret_cast<IMP>(+[](GCKeyboardObj*, objc::SEL) -> void* {
            static void* s_cat = make_nsstring("Keyboard");  // == GCProductCategoryKeyboard
            return s_cat;
        }));""",
    """        objc::register_method(cls_kb, "productCategory", reinterpret_cast<IMP>(+[](GCKeyboardObj*, objc::SEL) -> void* {
            static void* const s_fallback = make_nsstring("Keyboard");
            void* cat = gc_category_constant("Keyboard");
            return cat ? cat : s_fallback;  // the framework constant (== GCProductCategoryKeyboard)
        }));""",
)

open(path, "w").write(s)
print("R1 fix written:", path)
