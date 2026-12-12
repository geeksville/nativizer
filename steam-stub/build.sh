#!/usr/bin/env bash
# build.sh -- build the ARM64/x86_64 `libsteamworks4j.so` stub used by
# `nativizer --steam-stub`.
#
# The stub exports every Java_* JNI symbol of the game's steamworks4j build as
# a no-op (zeros), with a handful of overrides that make the game believe a
# healthy Steam client is present. It is a **development/demo tool**: no
# achievements, no Workshop, no multiplayer, no real SteamID.
#
#   steam-stub/build.sh                 # build aarch64 and x86_64
#   steam-stub/build.sh aarch64         # one arch
#
# Output: swapper/native-overrides/steam-stub/<arch>/{libsteamworks4j.so,libsteam_api.so}
# (git-ignored). nativizer finds it through
# `~/.local/share/nativizer/native-overrides/steam-stub/<arch>` (copy it there
# with `bin/install-native-overrides.sh`, or rsync it to a handheld) or
# `NATIVIZER_STEAM_STUB_DIR=<dir>`.
#
# Requirements: a C compiler for the target arch, and the JDK headers
# (`JAVA_HOME/include`). aarch64 needs `aarch64-linux-gnu-gcc` (devcontainer).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SYMBOLS="$ROOT/steam-stub/symbols.txt"
OUT="${STEAM_STUB_OUT:-$ROOT/swapper/native-overrides/steam-stub}"
GENERATED="$ROOT/steam-stub/build"
ARCHS=("$@")
if [[ ${#ARCHS[@]} -eq 0 ]]; then
    ARCHS=(aarch64 x86_64)
fi

die() { printf 'steam-stub: %s\n' "$*" >&2; exit 1; }
say() { printf '== %s\n' "$*"; }

[[ -f "$SYMBOLS" ]] || die "missing $SYMBOLS"
JAVA_HOME="${JAVA_HOME:-$(dirname "$(dirname "$(readlink -f "$(command -v javac)")")")}"
[[ -f "$JAVA_HOME/include/jni.h" ]] || die "jni.h not found under JAVA_HOME=$JAVA_HOME"

# Calls that decide whether the game boots: pretend Steam is initialised and
# logged in. Values are C expressions; strings are allocated with NewStringUTF.
overrides() {
    cat <<'EOF'
SteamAPI_isSteamRunningNative 1
SteamAppsNative_isSubscribed 1
SteamAppsNative_getAppBuildId 27112537
SteamUtilsNative_getAppID 1169040
SteamUtilsNative_getConnectedUniverse 1
SteamUtilsNative_isSteamRunningOnSteamDeck 1
SteamUserNative_getSteamID 76561197960689970LL
SteamAppsNative_getCurrentGameLanguage (jlong)(*env)->NewStringUTF(env, "english")
SteamAppsNative_getAvailableGameLanguages (jlong)(*env)->NewStringUTF(env, "english")
SteamUtilsNative_getIPCountry (jlong)(*env)->NewStringUTF(env, "US")
SteamFriendsNative_getPersonaName (jlong)(*env)->NewStringUTF(env, "Player")
EOF
}

for arch in "${ARCHS[@]}"; do
    case "$arch" in
        aarch64) CC="${STEAM_STUB_CC_AARCH64:-aarch64-linux-gnu-gcc}" ;;
        x86_64) CC="${STEAM_STUB_CC_X86_64:-cc}" ;;
        *) die "unsupported arch: $arch (aarch64|x86_64)" ;;
    esac
    command -v "$CC" >/dev/null 2>&1 || die "compiler not found: $CC"

    dest="$OUT/$arch"
    gen="$GENERATED/$arch"
    mkdir -p "$dest" "$gen"

    # One no-op stub per exported symbol; a jlong return covers boolean/int/
    # long/pointer returns (x0), which is every native here.
    {
        echo '#include <jni.h>'
        awk 'BEGIN { print "" } /^#/ { next }
             { printf "JNIEXPORT jlong JNICALL %s(JNIEnv *env, jclass klass, ...) { (void)env; (void)klass; return 0; }\n", $0 }' \
            "$SYMBOLS"
    } > "$gen/stub.c"

    while read -r cls value; do
        [[ -n "$cls" ]] || continue
        # ${1}${value}: a value starting with a digit must not become an octal
        # escape like \11.
        perl -pi -e "s/(Java_com_codedisaster_steamworks_${cls}\(JNIEnv \*env, jclass klass, \.\.\.\) \{ \(void\)env; \(void\)klass; return )0;/\${1}${value};/" \
            "$gen/stub.c"
    done < <(overrides)

    "$CC" -shared -fPIC -O2 -I"$JAVA_HOME/include" -I"$JAVA_HOME/include/linux" \
        -Wl,-soname,libsteamworks4j.so \
        -o "$dest/libsteamworks4j.so" "$gen/stub.c"
    # The game loads `steam_api` by name; an empty shim satisfies the loader.
    printf 'int nativizer_steam_api_stub;\n' > "$gen/empty.c"
    "$CC" -shared -fPIC -o "$dest/libsteam_api.so" "$gen/empty.c"

    exports="$(nm -D --defined-only "$dest/libsteamworks4j.so" | grep -c 'Java_')"
    expected="$(grep -vc '^#' "$SYMBOLS")"
    [[ "$exports" == "$expected" ]] || die "$arch: $exports exports, expected $expected"
    say "$arch: $exports symbols -> $dest"
done
