package nativizer.sim;

import org.lwjgl.Version;

import java.io.File;
import java.io.IOException;
import java.net.URL;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Enumeration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TreeMap;

/**
 * Answers the two questions the wrapper's swap mechanism depends on:
 *
 * <ul>
 *   <li>which classpath entry wins for each native resource (shadowing order)?</li>
 *   <li>which file did the JVM actually map (jar extraction vs. pre-populated
 *       directory vs. the Steam depot)?</li>
 * </ul>
 */
final class NativeReport {

    private static final List<String> LOADED = List.of(
            "liblwjgl.so",
            "libglfw.so",
            "liblwjgl_opengl.so",
            "libopenal.so",
            "liblwjgl_stb.so",
            "libsteamworks4j.so",
            "libsteam_api.so");

    private NativeReport() {
    }

    /** LWJGL's architecture directory name, derived the same way LWJGL does. */
    static String arch() {
        String raw = System.getProperty("os.arch", "").toLowerCase(Locale.ROOT);
        switch (raw) {
            case "amd64":
            case "x86_64":
                return "x64";
            case "aarch64":
            case "arm64":
                return "arm64";
            default:
                return raw;
        }
    }

    static Path expectedExtractionDir() {
        return Path.of(System.getProperty("java.io.tmpdir"),
                "lwjgl_" + System.getProperty("user.name"),
                Version.getVersion(),
                arch());
    }

    private static Map<String, String> nativeResources() {
        String base = "linux/" + arch() + "/org/lwjgl/";
        Map<String, String> resources = new LinkedHashMap<>();
        // System.mapLibraryName gives lib<name>.so on Linux, which is exactly
        // the file name inside the natives jars.
        resources.put("lwjgl", base + System.mapLibraryName("lwjgl"));
        resources.put("glfw", base + "glfw/" + System.mapLibraryName("glfw"));
        resources.put("opengl", base + "opengl/" + System.mapLibraryName("lwjgl_opengl"));
        resources.put("openal", base + "openal/" + System.mapLibraryName("openal"));
        resources.put("stb", base + "stb/" + System.mapLibraryName("lwjgl_stb"));
        // steamworks4j keeps its natives at the jar root, not under linux/<arch>/.
        resources.put("steamworks4j", System.mapLibraryName("steamworks4j"));
        resources.put("steam_api", System.mapLibraryName("steam_api"));
        return resources;
    }

    static void classpathResources(SimLog log, Result result) {
        log.out("== classpath native resources (arch=%s) ==", arch());
        log.out("java.class.path entries:");
        for (String entry : System.getProperty("java.class.path", "").split(File.pathSeparator)) {
            if (!entry.isEmpty()) {
                log.out("  %s", entry);
            }
        }

        ClassLoader loader = ClassLoader.getSystemClassLoader();
        boolean coreNativeFound = false;
        boolean steamNativeFound = false;
        for (Map.Entry<String, String> entry : nativeResources().entrySet()) {
            List<URL> urls = new ArrayList<>();
            try {
                Enumeration<URL> found = loader.getResources(entry.getValue());
                while (found.hasMoreElements()) {
                    urls.add(found.nextElement());
                }
            } catch (IOException e) {
                log.err("resource lookup failed for %s: %s", entry.getValue(), e);
            }
            log.out("resource %-13s %s", entry.getKey(), entry.getValue());
            if (urls.isEmpty()) {
                log.out("  <absent>");
            } else {
                for (int i = 0; i < urls.size(); i++) {
                    log.out("  [%d]%s %s", i, i == 0 ? " <- wins" : "         ", urls.get(i));
                }
            }
            if ("lwjgl".equals(entry.getKey()) && !urls.isEmpty()) {
                coreNativeFound = true;
            }
            if ("steamworks4j".equals(entry.getKey()) && !urls.isEmpty()) {
                steamNativeFound = true;
            }
        }

        String detail = "arch=" + arch()
                + ", lwjgl=" + (coreNativeFound ? "present" : "absent")
                + ", steamworks4j=" + (steamNativeFound ? "present" : "absent");
        if (coreNativeFound) {
            result.pass("classpath", detail);
        } else {
            result.fail("classpath",
                    "no LWJGL natives for " + arch() + " on the classpath (" + detail + ")");
        }
    }

    /**
     * Reads /proc/self/maps to prove where the natives were actually loaded
     * from. A native mapped from under steamapps/ is a hard failure: it means
     * the swap wrote into (or loaded from) the Steam depot.
     */
    static void loadedLibraries(SimLog log, Result result) {
        Path maps = Path.of("/proc/self/maps");
        if (!Files.isReadable(maps)) {
            result.skip("extraction", "/proc/self/maps is not readable on this OS");
            return;
        }
        TreeMap<String, Integer> mapped = new TreeMap<>();
        try {
            for (String line : Files.readAllLines(maps)) {
                int slash = line.indexOf('/');
                if (slash < 0) {
                    continue;
                }
                String file = line.substring(slash).trim();
                for (String name : LOADED) {
                    if (file.endsWith("/" + name)) {
                        mapped.merge(file, 1, Integer::sum);
                        break;
                    }
                }
            }
        } catch (IOException e) {
            result.skip("extraction", "could not read /proc/self/maps: " + e);
            return;
        }

        if (mapped.isEmpty()) {
            log.out("no LWJGL/Steamworks natives mapped yet");
            result.skip("extraction", "no natives loaded");
            return;
        }

        log.out("== loaded natives (/proc/self/maps) ==");
        boolean inDepot = false;
        for (String file : mapped.keySet()) {
            log.out("  %s", file);
            if (file.contains("/steamapps/")) {
                inDepot = true;
            }
        }

        Path expected = expectedExtractionDir();
        boolean allExpected = mapped.keySet().stream().allMatch(p -> p.startsWith(expected.toString()));
        log.out("expected extraction dir: %s (matches=%s)", expected, allExpected);

        if (inDepot) {
            result.fail("extraction", "a native was loaded from the Steam depot: " + mapped.keySet());
        } else if (allExpected) {
            result.pass("extraction", mapped.size() + " natives extracted to " + expected);
        } else {
            result.pass("extraction", "natives loaded from: " + mapped.keySet());
        }
    }
}


