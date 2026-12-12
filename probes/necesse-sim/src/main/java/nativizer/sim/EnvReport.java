package nativizer.sim;

import org.lwjgl.Version;
import org.lwjgl.system.Configuration;
import org.lwjgl.system.Platform;

import java.lang.management.ManagementFactory;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/** Prints the JVM/native-loading environment that the wrapper needs to reason about. */
final class EnvReport {

    private static final List<String> ENV_KEYS = List.of(
            "LD_PRELOAD",
            "LD_LIBRARY_PATH",
            "SteamAppId",
            "SteamGameId",
            "SteamClientLaunch",
            "SteamEnv",
            "SteamOverlayGameId",
            "STEAM_RUNTIME",
            "SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD",
            "SDL_GAMECONTROLLER_IGNORE_DEVICES",
            "DISPLAY",
            "WAYLAND_DISPLAY",
            "XDG_SESSION_TYPE",
            "XDG_STATE_HOME",
            "MESA_LOADER_DRIVER_OVERRIDE",
            "MESA_GL_VERSION_OVERRIDE",
            "MESA_GLTHREAD",
            "TU_DEBUG",
            "MESA_SHADER_CACHE_DIR",
            "__GL_SHADER_DISK_CACHE_PATH",
            "GAMESCOPE_WAYLAND_DISPLAY",
            "JAVA_HOME");

    private EnvReport() {
    }

    static void run(SimLog log, Result result) {
        log.out("== environment ==");
        log.out("java.home=%s", property("java.home"));
        log.out("java.version=%s (%s)", property("java.version"), property("java.vendor"));
        log.out("java.vm=%s %s", property("java.vm.name"), property("java.vm.version"));
        log.out("os=%s %s", property("os.name"), property("os.version"));
        log.out("os.arch=%s (lwjgl arch=%s)", property("os.arch"), NativeReport.arch());
        log.out("lwjgl=%s", Version.getVersion());
        log.out("platform=%s", Platform.get().getName());
        log.out("user.name=%s", property("user.name"));
        log.out("user.dir=%s", property("user.dir"));
        log.out("java.io.tmpdir=%s", property("java.io.tmpdir"));
        log.out("jvm.inputs=%s", ManagementFactory.getRuntimeMXBean().getInputArguments());
        log.out("org.lwjgl.librarypath=%s", property("org.lwjgl.librarypath"));
        log.out("org.lwjgl.system.SharedLibraryExtractPath=%s", Configuration.SHARED_LIBRARY_EXTRACT_PATH.get());
        log.out("org.lwjgl.system.SharedLibraryExtractDirectory=%s",
                Configuration.SHARED_LIBRARY_EXTRACT_DIRECTORY.get());
        log.out("com.codedisaster.steamworks.SharedLibraryExtractPath=%s",
                property("com.codedisaster.steamworks.SharedLibraryExtractPath"));

        Map<String, String> env = new TreeMap<>();
        for (String key : ENV_KEYS) {
            String value = System.getenv(key);
            if (value != null) {
                env.put(key, value);
            }
        }
        for (Map.Entry<String, String> entry : env.entrySet()) {
            log.out("env %s=%s", entry.getKey(), entry.getValue());
        }

        Path expected = NativeReport.expectedExtractionDir();
        log.out("expected native extraction dir=%s", expected);

        result.pass("env", property("java.version") + " / " + NativeReport.arch()
                + " / lwjgl " + Version.getVersion());
    }

    static String property(String name) {
        String value = System.getProperty(name);
        return value == null ? "<unset>" : value;
    }
}
