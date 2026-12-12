package nativizer.sim;

import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

/** Command-line options for {@link NecesseSim}. */
final class Options {

    boolean help;
    boolean headless;
    boolean fullscreen;
    boolean vsync;
    boolean noAudio;
    boolean steam;
    boolean steamOptional;
    boolean skipRestart;
    boolean requireGamepad;
    boolean badJni;
    boolean crashEarly;
    double seconds = 3.0;
    int fps = 60;
    double audioSeconds = 0.4;
    double gamepadSeconds = 0.0;
    long slowStartMs = 0;
    String steamInitFail;
    Path stateDir;
    Path logPath;
    Path jsonPath;
    List<String> requiredOverride;

    /** Which subsystems must pass for the process to exit 0. */
    Set<String> required() {
        if (requiredOverride != null) {
            return new LinkedHashSet<>(requiredOverride);
        }
        Set<String> required = new LinkedHashSet<>();
        required.add("env");
        required.add("classpath");
        if (!headless) {
            required.add("window");
            required.add("gl");
        }
        if (!noAudio) {
            required.add("audio");
        }
        if (requireGamepad) {
            required.add("gamepad");
        }
        if (steam && !steamOptional) {
            required.add("steam");
        }
        return required;
    }

    static Options parse(String[] args) {
        Options options = new Options();
        for (int i = 0; i < args.length; i++) {
            String name = args[i];
            String inline = null;
            int eq = name.indexOf('=');
            if (name.startsWith("--") && eq > 2) {
                inline = name.substring(eq + 1);
                name = name.substring(0, eq);
            }
            switch (name) {
                case "-h":
                case "--help":
                    options.help = true;
                    break;
                case "--headless":
                    options.headless = true;
                    break;
                case "--fullscreen":
                    options.fullscreen = true;
                    break;
                case "--vsync":
                    options.vsync = true;
                    break;
                case "--no-audio":
                    options.noAudio = true;
                    break;
                case "--steam":
                    options.steam = true;
                    break;
                case "--no-steam":
                    options.steam = false;
                    options.steamOptional = false;
                    break;
                case "--steam-optional":
                    options.steam = true;
                    options.steamOptional = true;
                    break;
                case "--no-restart":
                    options.skipRestart = true;
                    break;
                case "--require-gamepad":
                    options.requireGamepad = true;
                    break;
                case "--bad-jni":
                    options.badJni = true;
                    break;
                case "--crash-early":
                    options.crashEarly = true;
                    break;
                case "--steam-init-fail":
                    options.steam = true;
                    options.steamInitFail = inline != null ? inline : "hang";
                    checkInitFailMode(options.steamInitFail);
                    break;
                case "--seconds":
                    options.seconds = asDouble(name, inline != null ? inline : next(args, ++i, name));
                    break;
                case "--fps":
                    options.fps = (int) asDouble(name, inline != null ? inline : next(args, ++i, name));
                    break;
                case "--audio-seconds":
                    options.audioSeconds = asDouble(name, inline != null ? inline : next(args, ++i, name));
                    break;
                case "--gamepad-seconds":
                    options.gamepadSeconds = asDouble(name, inline != null ? inline : next(args, ++i, name));
                    break;
                case "--slow-start":
                    options.slowStartMs = (long) asDouble(name, inline != null ? inline : next(args, ++i, name));
                    break;
                case "--log":
                    options.logPath = Path.of(inline != null ? inline : next(args, ++i, name));
                    break;
                case "--json":
                    options.jsonPath = Path.of(inline != null ? inline : next(args, ++i, name));
                    break;
                case "--state-dir":
                    options.stateDir = Path.of(inline != null ? inline : next(args, ++i, name));
                    break;
                case "--require":
                    List<String> names = new ArrayList<>();
                    for (String part : (inline != null ? inline : next(args, ++i, name)).split(",")) {
                        if (!part.isBlank()) {
                            names.add(part.trim());
                        }
                    }
                    options.requiredOverride = names;
                    break;
                default:
                    throw new IllegalArgumentException("unknown option: " + args[i]);
            }
        }
        return options;
    }

    private static void checkInitFailMode(String mode) {
        if (!"hang".equals(mode) && !"exit".equals(mode)) {
            throw new IllegalArgumentException(
                    "--steam-init-fail expects 'hang' or 'exit', got: " + mode);
        }
    }

    private static String next(String[] args, int index, String name) {
        if (index >= args.length) {
            throw new IllegalArgumentException(name + " needs a value");
        }
        return args[index];
    }

    private static double asDouble(String name, String value) {
        try {
            return Double.parseDouble(value);
        } catch (NumberFormatException e) {
            throw new IllegalArgumentException(name + " expects a number, got: " + value);
        }
    }

    static void printUsage() {
        System.out.println("necesse-sim -- Necesse runtime reproducer (Steam app " + NecesseSim.APPID + ")");
        System.out.println();
        System.out.println("usage: java -cp '<necesse-sim libs>:<extra>' nativizer.sim.NecesseSim [options]");
        System.out.println();
        System.out.println("subsystems:");
        System.out.println("  env/classpath   always run (JVM facts, native resource precedence)");
        System.out.println("  window/gl       GLFW window + OpenGL (skipped with --headless)");
        System.out.println("  audio           OpenAL tone (skipped with --no-audio)");
        System.out.println("  gamepad         GLFW joystick enumeration (--gamepad-seconds/--require-gamepad)");
        System.out.println("  steam           Steamworks init + readout (--steam)");
        System.out.println();
        System.out.println("options:");
        System.out.println("  --headless                 no GLFW window / GL context");
        System.out.println("  --fullscreen               create the window on the primary monitor");
        System.out.println("  --vsync                    enable swap interval 1");
        System.out.println("  --seconds N                render duration (default 3, 0 = until ESC)");
        System.out.println("  --fps N                    frame cap (default 60, 0 = uncapped)");
        System.out.println("  --no-audio                 skip OpenAL");
        System.out.println("  --audio-seconds N          tone length (default 0.4)");
        System.out.println("  --gamepad-seconds N        poll joysticks for N seconds");
        System.out.println("  --require-gamepad          fail if no joystick is present");
        System.out.println("  --steam                    run Steamworks (required)");
        System.out.println("  --no-steam                 do not run Steamworks (default)");
        System.out.println("  --steam-optional           run Steamworks, do not require it");
        System.out.println("  --no-restart               skip SteamAPI.restartAppIfNecessary");
        System.out.println("  --steam-init-fail[=hang]   simulate the steamfailed dialog + hang");
        System.out.println("  --steam-init-fail=exit     simulate init failure, then exit " + NecesseSim.EXIT_STEAM);
        System.out.println("  --crash-early              halt with " + NecesseSim.EXIT_CRASH_EARLY + " after the env report");
        System.out.println("  --bad-jni                  force UnsatisfiedLinkError (exit " + NecesseSim.EXIT_BAD_JNI + ")");
        System.out.println("  --slow-start MS            sleep before doing anything");
        System.out.println("  --require a,b,c            explicit required-subsystem list");
        System.out.println("  --state-dir DIR            log root (default $XDG_STATE_HOME/nativizer/necesse-sim)");
        System.out.println("  --log FILE                 log file (default <state-dir>/latest.log)");
        System.out.println("  --json FILE                result file (default <state-dir>/result.json)");
        System.out.println("  -h, --help                 this text");
        System.out.println();
        System.out.println("exit codes: 0 pass, 1 fail, 2 usage, 10 env, 11 window, 12 gl, 13 audio,");
        System.out.println("            14 gamepad, 15 steam, 16 extraction, 20 bad-jni, 139 crash-early");
    }
}


