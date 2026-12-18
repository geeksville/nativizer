"""Throwaway diagnostic (mac-experiment R1): log the GameController -isKindOfClass: checks the game makes."""
path = "runtime/objc/objc_runtime.cpp"
s = open(path).read()

helper = '''// DIAGNOSTIC (mac-experiment R1, 2026-12-17): a game's controller-glyph choice follows the controller
// *type* it decides its pad is, and that decision is a chain of -isKindOfClass: against GameController
// classes. Log every such check once per (receiver class, queried class) pair, so the device log names
// exactly what the game compares the virtual pad against. Throwaway: not part of any patch series.
namespace {
char g_gc_kind_seen[256][64];
int g_gc_kind_seen_n = 0;
std::mutex g_gc_kind_mtx;
void log_gc_kind_check(const ObjcClass* recv, const ObjcClass* target, bool ok) {
    const char* r = recv ? recv->name : nullptr;
    const char* t = target ? target->name : nullptr;
    if (!r || !t) return;
    if (!(r[0] == 'G' && r[1] == 'C') && !(t[0] == 'G' && t[1] == 'C')) return;
    char key[64];
    std::snprintf(key, sizeof key, "%s -> %s", r, t);
    {
        std::lock_guard<std::mutex> lock(g_gc_kind_mtx);
        for (int i = 0; i < g_gc_kind_seen_n; ++i) {
            bool same = true;
            for (int k = 0; k < 64 && same; ++k) same = (g_gc_kind_seen[i][k] == key[k]);
            if (same) return;
        }
        if (g_gc_kind_seen_n >= 256) return;
        for (int k = 0; k < 64; ++k) g_gc_kind_seen[g_gc_kind_seen_n][k] = key[k];
        ++g_gc_kind_seen_n;
    }
    MLR_LOGI(kTag, "GameController type check: -isKindOfClass: %s -> %s: %s", r, t, ok ? "YES" : "NO");
}
}  // namespace

'''

old = """        const ObjcClass* target = normalize_class(cls);
        int depth = 0;
        for (const ObjcClass* c = dispatch_class_of(self); c != nullptr && depth < 64;
             c = normalize_class(superclass_of(c)), ++depth) {
            if (!is_host_class(c)) break;  // a chain link the runtime did not create: no match, nothing to read
            if (c == target) return true;
        }
        return false;"""
new = """        const ObjcClass* target = normalize_class(cls);
        const ObjcClass* const recv = dispatch_class_of(self);
        int depth = 0;
        for (const ObjcClass* c = recv; c != nullptr && depth < 64;
             c = normalize_class(superclass_of(c)), ++depth) {
            if (!is_host_class(c)) break;  // a chain link the runtime did not create: no match, nothing to read
            if (c == target) {
                log_gc_kind_check(recv, target, true);
                return true;
            }
        }
        log_gc_kind_check(recv, target, false);
        return false;"""
assert s.count(old) == 1, "ns_is_kind_of shape changed again"
s = s.replace(old, new, 1)
marker = "bool ns_is_kind_of(ObjcObject* self, SEL, ObjcClass* cls) {"
assert s.count(marker) == 1
s = s.replace(marker, helper + marker, 1)
open(path, "w").write(s)
print("diagnostic written:", path)
