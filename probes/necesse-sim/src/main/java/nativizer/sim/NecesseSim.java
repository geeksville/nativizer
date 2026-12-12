package nativizer.sim;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import java.util.Set;

/**
 * necesse-sim: a miniature Necesse runtime stack.
 *
 * <p>Runs the same pieces the game does (LWJGL native extraction, a GLFW +
 * OpenGL window, OpenAL, Steamworks via the game's library-loader pattern) and
 * reports facts the wrapper needs: which native resource won on the classpath,
 * where the JVM actually loaded each .so from, and whether Steamworks init
 * succeeds. Supports deterministic fault injection so the watchdog/fallback
 * paths can be exercised without the real game.
 */
public final class NecesseSim {

    public static final int APPID = 1169040;

    public static final int EXIT_OK = 0;
    public static final int EXIT_FAIL = 1;
    public static final int EXIT_USAGE = 2;
    public static final int EXIT_ENV = 10;
    public static final int EXIT_WINDOW = 11;
    public static final int EXIT_GL = 12;
    public static final int EXIT_AUDIO = 13;
    public static final int EXIT_GAMEPAD = 14;
    public static final int EXIT_STEAM = 15;
    public static final int EXIT_EXTRACTION = 16;
    public static final int EXIT_BAD_JNI = 20;
    public static final int EXIT_CRASH_EARLY = 139;

    private NecesseSim() {
    }

    public static void main(String[] argv) {
        Options options;
        try {
            options = Options.parse(argv);
        } catch (IllegalArgumentException e) {
            System.err.println("necesse-sim: " + e.getMessage());
            Options.printUsage();
            System.exit(EXIT_USAGE);
            return;
        }
        if (options.help) {
            Options.printUsage();
            return;
        }

        Path stateDir = options.stateDir != null ? options.stateDir : defaultStateDir();
        Path logPath = options.logPath != null ? options.logPath : stateDir.resolve("latest.log");
        Path jsonPath = options.jsonPath != null ? options.jsonPath : stateDir.resolve("result.json");

        Result result = new Result();
        SimLog log;
        try {
            log = new SimLog(logPath);
        } catch (IOException e) {
            System.err.println("necesse-sim: cannot open log " + logPath + ": " + e);
            System.exit(EXIT_FAIL);
            return;
        }

        int exit;
        try {
            exit = runAll(options, log, result, argv, jsonPath, stateDir);
        } catch (Throwable t) {
            log.err("uncaught failure: %s", t);
            result.forceFailure(t.toString());
            exit = EXIT_FAIL;
            try {
                writeSummary(log, result, options, argv, jsonPath, exit);
            } catch (Throwable ignored) {
                // already failing; nothing useful left to do
            }
        } finally {
            RenderTest.shutdown();
            log.close();
        }
        System.exit(exit);
    }

    private static Path defaultStateDir() {
        String xdg = System.getenv("XDG_STATE_HOME");
        Path base = xdg != null && !xdg.isBlank()
                ? Path.of(xdg)
                : Path.of(System.getProperty("user.home"), ".local", "state");
        return base.resolve("nativizer").resolve("necesse-sim");
    }

    private static int runAll(Options options, SimLog log, Result result, String[] argv,
                              Path jsonPath, Path stateDir) throws Exception {
        log.out("necesse-sim 0.1.0 -- %s", String.join(" ", argv));
        log.out("state dir=%s", stateDir);

        sleep(options.slowStartMs);

        EnvReport.run(log, result);
        NativeReport.classpathResources(log, result);

        if (options.crashEarly) {
            log.out("SIM_FAULT crash-early");
            result.forceFailure("crash-early fault injected");
            return writeSummary(log, result, options, argv, jsonPath, EXIT_CRASH_EARLY);
        }

        if (options.badJni) {
            log.out("SIM_FAULT bad-jni: loading a nonexistent JNI library");
            try {
                org.lwjgl.system.Library.loadSystem("com.codedisaster.steamworks",
                        "nonexistent_fault_injection_library");
            } catch (UnsatisfiedLinkError e) {
                log.out("SIM_FAULT bad-jni caught UnsatisfiedLinkError: %s", e.getMessage());
                result.forceFailure("bad-jni fault injected");
                return writeSummary(log, result, options, argv, jsonPath, EXIT_BAD_JNI);
            }
            result.forceFailure("bad-jni did not raise UnsatisfiedLinkError");
            return writeSummary(log, result, options, argv, jsonPath, EXIT_FAIL);
        }

        if (options.steamInitFail != null) {
            int code = SteamTest.simulateInitFailure(options.steamInitFail, log);
            result.fail("steam", "simulated init failure (" + options.steamInitFail + ")");
            return writeSummary(log, result, options, argv, jsonPath, code);
        }
        if (options.steam) {
            SteamTest.run(log, result, options.skipRestart);
        } else {
            result.skip("steam", "not requested (--steam)");
        }

        if (options.headless) {
            result.skip("window", "--headless");
            result.skip("gl", "--headless");
        } else if (RenderTest.initGlfw(log, result)) {
            RenderTest.run(options, log, result);
        }

        if (options.gamepadSeconds > 0 || options.requireGamepad) {
            GamepadTest.run(log, result, RenderTest.isInitialized(),
                    options.requireGamepad, options.gamepadSeconds);
        } else {
            result.skip("gamepad", "not requested (--gamepad-seconds/--require-gamepad)");
        }

        if (options.noAudio) {
            result.skip("audio", "--no-audio");
        } else {
            AudioTest.run(options.audioSeconds, log, result);
        }

        NativeReport.loadedLibraries(log, result);

        Set<String> required = options.required();
        int exit = result.exitCode(required);
        return writeSummary(log, result, options, argv, jsonPath, exit);
    }

    private static int writeSummary(SimLog log, Result result, Options options, String[] argv,
                                    Path jsonPath, int exit) {
        Set<String> required = options.required();
        for (Map.Entry<String, Result.Item> entry : result.items().entrySet()) {
            log.out("SIM_RESULT %s=%s (%s)", entry.getKey(),
                    entry.getValue().status, entry.getValue().detail);
        }
        log.out("SIM_RESULT overall=%s exit=%d required=%s",
                result.overall(required), exit, required);

        String json = result.toJson(required, exit, argv);
        log.out("SIM_RESULT_JSON %s", json);
        try {
            Files.createDirectories(jsonPath.toAbsolutePath().getParent());
            Files.writeString(jsonPath, json + System.lineSeparator());
            log.out("result written to %s", jsonPath);
        } catch (IOException e) {
            log.err("could not write %s: %s", jsonPath, e);
        }
        log.out("log written to %s", log.path());
        log.flush();
        return exit;
    }

    private static void sleep(long millis) {
        if (millis <= 0) {
            return;
        }
        try {
            Thread.sleep(millis);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
