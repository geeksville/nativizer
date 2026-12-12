#!/usr/bin/env bash
# build.sh -- build an ARM64 `libsteamworks4j.so` that the FAIR
# steamworks4j-1.10.2 build in Necesse can load.
#
# Inputs:
#   vendor/steamworks4j      pinned git submodule, upstream tag 1.10.0
#   Steamworks SDK 1.64      fetched by fetch-sdk.sh (linuxarm64)
#   fair-compat.cpp          the 18 FAIR-only JNI functions + SteamUGC
#                            signature compatibility
#
# Output:
#   swapper/native-overrides/steamworks4j/1.10.2/aarch64/
#     libsteamworks4j.so     our build (upstream 351 exports + 18 FAIR ones)
#     libsteam_api.so        Valve's linuxarm64 shim from the SDK
#
# The pair is staged on a device with NATIVIZER_STEAMWORKS_LIB=<that dir>.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$ROOT/vendor/steamworks4j"
SDK="${STEAMWORKS_SDK_DIR:-$ROOT/artifacts/steamworks-sdk/1.64}"
OUT="${STEAMWORKS4J_OUT:-$ROOT/swapper/native-overrides/steamworks4j/1.10.2/aarch64}"
WORK="${STEAMWORKS4J_BUILD_DIR:-$ROOT/artifacts/steamworks4j-build}"
JARS="$ROOT/artifacts/jnigen"
CXX="${STEAMWORKS4J_CXX:-aarch64-linux-gnu-g++}"
JAVAC="${JAVAC:-javac}"
JAVA="${JAVA:-java}"

say() { printf '== %s\n' "$*"; }
die() { printf 'build-steamworks4j: %s\n' "$*" >&2; exit 1; }

[[ -d "$SRC/java-wrapper/src/main/java" ]] ||
    die "missing submodule: run 'git submodule update --init vendor/steamworks4j'"
command -v "$CXX" >/dev/null 2>&1 || die "compiler not found: $CXX"
command -v "$JAVAC" >/dev/null 2>&1 || die "javac not found"
command -v "$JAVA" >/dev/null 2>&1 || die "java not found"

if [[ ! -f "$SDK/include/steam/steam_api.h" || ! -f "$SDK/lib/steam/libsteam_api.so" ]]; then
    "$ROOT/steamworks4j-build/fetch-sdk.sh" 1.64
fi
[[ -f "$SDK/include/steam/steam_api.h" ]] || die "SDK headers missing under $SDK"
[[ -f "$SDK/lib/steam/libsteam_api.so" ]] || die "SDK linuxarm64 lib missing under $SDK"

say "work tree: $WORK"
rm -rf "$WORK"
mkdir -p "$WORK/src" "$WORK/classes" "$WORK/jnigen-classes" "$JARS"
cp -a "$SRC/." "$WORK/src/"

# --- FAIR compatibility: the depot's Java has no *includeLocallyDisabled args
UGCNATIVE="$WORK/src/java-wrapper/src/main/java/com/codedisaster/steamworks/SteamUGCNative.java"
perl -pi -e \
    's/static native int getNumSubscribedItems\(boolean includeLocallyDisabled\);/static native int getNumSubscribedItems();/;' \
    -e 's/GetNumSubscribedItems\(includeLocallyDisabled\)/GetNumSubscribedItems()/;' \
    -e 's/static native int getSubscribedItems\(long\[\] files, int maxEntries, boolean includeLocallyDisabled\);/static native int getSubscribedItems(long[] files, int maxEntries);/;' \
    -e 's/GetSubscribedItems\(\(PublishedFileId_t\*\) files, maxEntries, includeLocallyDisabled\)/GetSubscribedItems((PublishedFileId_t*) files, maxEntries)/;' \
    "$UGCNATIVE"
# The Java wrapper must still compile (jnigen needs target/classes); keep its
# public methods but call the FAIR-shaped natives.
UGCJAVA="$WORK/src/java-wrapper/src/main/java/com/codedisaster/steamworks/SteamUGC.java"
perl -pi -e \
    's/SteamUGCNative\.getNumSubscribedItems\(includeLocallyDisabled\)/SteamUGCNative.getNumSubscribedItems()/;' \
    -e 's/SteamUGCNative\.getSubscribedItems\(ids, publishedFileIds\.length, includeLocallyDisabled\)/SteamUGCNative.getSubscribedItems(ids, publishedFileIds.length)/;' \
    "$UGCJAVA"
grep -q 'static native int getNumSubscribedItems();' "$UGCNATIVE" ||
    die "SteamUGC signature patch did not apply"

# --- jnigen (libgdx's generator) turns the /*JNI ... */ comments into C++
fetch_jar() {
    local url="$1" dest="$2"
    [[ -f "$dest" ]] && return 0
    say "fetching $(basename "$dest")"
    curl -fsSL --retry 3 -o "$dest.tmp" "$url" || die "download failed: $url"
    mv "$dest.tmp" "$dest"
}
fetch_jar "https://repo1.maven.org/maven2/com/badlogicgames/gdx/gdx-jnigen/2.3.1/gdx-jnigen-2.3.1.jar" \
    "$JARS/gdx-jnigen-2.3.1.jar"
fetch_jar "https://repo1.maven.org/maven2/com/github/javaparser/javaparser-core/3.14.14/javaparser-core-3.14.14.jar" \
    "$JARS/javaparser-core-3.14.14.jar"

say "compiling the Java wrapper (for jnigen)"
(
    cd "$WORK/src"
    mapfile -t JAVA_SOURCES < <(find java-wrapper/src/main/java -name '*.java')
    "$JAVAC" -nowarn -d java-wrapper/target/classes "${JAVA_SOURCES[@]}"
)
"$JAVAC" -cp "$JARS/gdx-jnigen-2.3.1.jar" -d "$WORK/jnigen-classes" \
    "$WORK/src/jnigen/src/main/java/com/codedisaster/steamworks/jnigen/JNICodeGenerator.java"

say "generating native sources"
(
    cd "$WORK/src"
    "$JAVA" -cp "$JARS/gdx-jnigen-2.3.1.jar:$JARS/javaparser-core-3.14.14.jar:$WORK/jnigen-classes" \
        com.codedisaster.steamworks.jnigen.JNICodeGenerator >"$WORK/jnigen.log"
)
[[ -f "$WORK/src/java-wrapper/src/main/native/com_codedisaster_steamworks_SteamUGCNative.cpp" ]] ||
    die "jnigen produced no sources (see $WORK/jnigen.log)"

say "compiling libsteamworks4j.so ($CXX)"
mapfile -t NATIVE_SOURCES < <(find "$WORK/src/java-wrapper/src/main/native" -name '*.cpp' | sort)
mkdir -p "$OUT"
"$CXX" -std=c++11 -fPIC -shared -O2 -DNDEBUG -DLINUX \
    -I"$WORK/src/java-wrapper/src/main/native/include/jni" \
    -I"$WORK/src/java-wrapper/src/main/native/include/jni/linux" \
    -I"$SDK/include" -I"$SDK/include/steam" \
    -I"$WORK/src/java-wrapper/src/main/native" \
    "${NATIVE_SOURCES[@]}" "$ROOT/steamworks4j-build/fair-compat.cpp" \
    -L"$SDK/lib/steam" -lsteam_api \
    -Wl,-rpath,'$ORIGIN' -Wl,-soname,libsteamworks4j.so \
    -o "$OUT/libsteamworks4j.so"
cp -f "$SDK/lib/steam/libsteam_api.so" "$OUT/libsteam_api.so"

# --- verify the ABI the game expects ----------------------------------------
expected="$WORK/expected-symbols.txt"
grep -v '^#' "$ROOT/steam-stub/symbols.txt" | sort -u > "$expected"
ours="$WORK/ours-symbols.txt"
nm -D --defined-only "$OUT/libsteamworks4j.so" | awk '{print $3}' | grep '^Java_' | sort -u > "$ours"
missing="$(comm -23 "$expected" "$ours")"
extra="$(comm -13 "$expected" "$ours")"
[[ -z "$missing" ]] || {
    echo "$missing" | sed 's/^/  missing: /' >&2
    die "$(echo "$missing" | wc -l) FAIR symbols are not exported"
}
[[ -z "$extra" ]] || echo "$extra" | sed 's/^/  note: extra symbol: /'

for lib in "$OUT/libsteamworks4j.so" "$OUT/libsteam_api.so"; do
    case "$(file -b "$lib")" in
        *AArch64* | *aarch64*) ;;
        *) die "$lib is not aarch64" ;;
    esac
done
say "exports: $(wc -l < "$ours") Java_* symbols (FAIR expects $(wc -l < "$expected"))"
say "output: $OUT"
ls -l "$OUT"
sha256sum "$OUT"/*.so
