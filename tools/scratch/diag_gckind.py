"""Throwaway diagnostic (mac-experiment R1): log the GameController -isKindOfClass: checks the game makes.

The controller-glyph set a game draws follows the *type* it decides the pad is, and that decision is a
chain of -isKindOfClass: against GameController classes (GCDualSenseGamepad / GCDualShockGamepad / ...).
This names exactly what the game looks for, so we know what the virtual pad must be.

Not exported as a patch: it lives in artifacts/build/src (the combined tree) for one diagnostic run.
"""
path = "runtime/objc/objc_runtime.cpp"
s = open(path).read()

helper = '''// DIAGNOSTIC (mac-experiment R1, 2026-12-17): a game's controller-glyph choice follows the controller
// *type* it decides its pad is, and that decision is a chain of -isKindOfClass: against GameController
// classes. Log every such check once per (receiver class, queried class) pair, so the device log names
// exactly what the game compares the virtual pad against. Remove before any release build.
namespace {
std::mutex g_gc_kind_mtx;
std::vector<std::string> g_gc_kind_seen;
void log_gc_kind_check(const ObjcClass* recv, const ObjcClass* target, bool ok) {
    const char* r = recv ? recv->name : nullptr;
    const char* t = target ? target->name : nullptr;
    if (!r || !t) return;
    if (std::strncmp(r, "GC", 2) != 0 && std::strncmp(t, "GC", 2) != 0) return;
    const std::string key = std::string(r) + " -> " + t;
    {
        std::lock_guard lock(g_gc_kind_mtx);
        bool seen = false;
        for (const std::string& k : g_gc_kind_seen) {
            if (k == key) {
                seen = true;
                break;
            }
        }
        if (seen) return;
        if (g_gc_kind_seen.size() < 256) g_gc_kind_seen.push_back(key);
    }
    MLR_LOGI(kTag, "GameController type check: -isKindOfClass: %s -> %s: %s", r, t, ok ? "YES" : "NO");
}
}  // namespace

'''

old = """bool ns_is_kind_of(ObjcObject* self, SEL, ObjcClass* cls) {
    if (!legacy()) {
        stat_add(kStKindOf);
        if (!self || !is_valid_heap_objc_ptr(self)) return false;
        const ObjcClass* target = normalize_class(cls);
        int depth = 0;
        for (const ObjcClass* c = normalize_class(self->isa); c != nullptr && depth < 64;
             c = normalize_class(superclass_of(c)), ++depth) {
            if (c == target) return true;
        }
        return false;
    }"""
new = """bool ns_is_kind_of(ObjcObject* self, SEL, ObjcClass* cls) {
    if (!legacy()) {
        stat_add(kStKindOf);
        if (!self || !is_valid_heap_objc_ptr(self)) return false;
        const ObjcClass* target = normalize_class(cls);
        const ObjcClass* const recv = normalize_class(self->isa);
        int depth = 0;
        for (const ObjcClass* c = recv; c != nullptr && depth < 64;
             c = normalize_class(superclass_of(c)), ++depth) {
            if (c == target) {
                log_gc_kind_check(recv, target, true);
                return true;
            }
        }
        log_gc_kind_check(recv, target, false);
        return false;
    }"""
assert s.count(old) == 1, "ns_is_kind_of shape changed"
s = s.replace(old, new, 1)
marker = "bool ns_is_kind_of(ObjcObject* self, SEL, ObjcClass* cls) {"
assert s.count(marker) == 1
s = s.replace(marker, helper + marker, 1)
open(path, "w").write(s)
print("diagnostic written:", path)
