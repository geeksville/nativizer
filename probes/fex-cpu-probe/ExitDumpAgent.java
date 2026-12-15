import java.lang.instrument.Instrumentation;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.Map;

/**
 * Dumps *why* a JVM exited: the Java stack of the thread that called
 * {@code System.exit}, a rolling all-thread snapshot, uncaught exceptions and
 * the shutdown path.
 *
 * Injected with {@code JAVA_TOOL_OPTIONS} so nothing on disk changes:
 *
 * <pre>
 * JAVA_TOOL_OPTIONS="-javaagent:Z:/path/exitdump.jar -Djava.security.manager=allow
 *                    -Dexitdump.out=Z:/path/exitdump.txt"
 * </pre>
 *
 * {@code SecurityManager.checkExit} is the only reliable hook for "the game
 * decided to exit" (`Runtime.halt` and a native {@code ExitProcess} bypass it,
 * so there is also a rolling snapshot + shutdown hook). The manager is made
 * permissive - only {@code checkExit} is overridden - because a stock manager
 * would apply a policy that denies the game its file/GL access.
 */
public class ExitDumpAgent {
    private static final String OUT = System.getProperty("exitdump.out", "exitdump.txt");
    private static final String LAST = System.getProperty("exitdump.last", OUT + ".last");
    private static final long MAX_BYTES = 8L << 20;

    public static void premain(String args, Instrumentation inst) {
        dump("premain pid=" + ProcessHandle.current().pid() + " jvm=" + System.getProperty("java.version"));
        try {
            Thread.setDefaultUncaughtExceptionHandler((thread, error) -> {
                write("UNCAUGHT in " + thread.getName() + ": " + error);
                Throwable cause = error;
                while (cause != null) {
                    for (StackTraceElement element : cause.getStackTrace()) {
                        write("    at " + element);
                    }
                    cause = cause.getCause();
                    if (cause != null) {
                        write("    caused by " + cause);
                    }
                }
            });
            write("uncaught handler installed");
        } catch (Throwable t) {
            write("uncaught handler failed: " + t);
        }

        Thread snapshot = new Thread(() -> {
            while (true) {
                try {
                    Thread.sleep(Long.getLong("exitdump.period", 5000L));
                } catch (Throwable ignored) {
                    // keep going
                }
                dump("snapshot");
            }
        }, "exitdump-snapshot");
        snapshot.setDaemon(true);
        snapshot.start();
        write("snapshot thread started");

        try {
            Runtime.getRuntime().addShutdownHook(new Thread(() -> dump("shutdown-hook"), "exitdump-shutdown"));
            write("shutdown hook installed");
        } catch (Throwable t) {
            write("shutdown hook failed: " + t);
        }

        try {
            SecurityManager manager = new SecurityManager() {
                @Override
                public void checkExit(int status) {
                    dump("checkExit status=" + status + " by " + Thread.currentThread().getName());
                }

                @Override
                public void checkPermission(java.security.Permission permission) {
                    // permissive: the game must keep working
                }

                @Override
                public void checkPermission(java.security.Permission permission, Object context) {
                    // permissive
                }
            };
            System.setSecurityManager(manager);
            write("security manager installed");
        } catch (Throwable t) {
            write("security manager failed (needs -Djava.security.manager=allow): " + t);
        }
    }

    private static void dump(String reason) {
        try {
            StringBuilder builder = new StringBuilder();
            builder.append("==== ").append(reason).append(" @")
                    .append(new java.util.Date()).append('\n');
            Map<Thread, StackTraceElement[]> stacks = Thread.getAllStackTraces();
            for (Map.Entry<Thread, StackTraceElement[]> entry : stacks.entrySet()) {
                Thread thread = entry.getKey();
                builder.append("-- ").append(thread.getName()).append(" state=").append(thread.getState())
                        .append(thread.isDaemon() ? " daemon" : "").append('\n');
                for (StackTraceElement element : entry.getValue()) {
                    builder.append("    at ").append(element).append('\n');
                }
            }
            write(builder.toString());
            try {
                Files.writeString(Path.of(LAST), builder.toString(),
                        StandardOpenOption.CREATE, StandardOpenOption.TRUNCATE_EXISTING);
            } catch (Throwable ignored) {
                // best effort
            }
        } catch (Throwable t) {
            write("dump failed: " + t);
        }
    }

    private static void write(String text) {
        try {
            Path path = Path.of(OUT);
            if (Files.exists(path) && Files.size(path) > MAX_BYTES) {
                Files.writeString(path, "==== truncated ====\n",
                        StandardOpenOption.CREATE, StandardOpenOption.TRUNCATE_EXISTING);
            }
            Files.writeString(path, text + "\n",
                    StandardOpenOption.CREATE, StandardOpenOption.APPEND);
        } catch (Throwable t) {
            System.out.println("exitdump write failed: " + t);
        }
    }
}
