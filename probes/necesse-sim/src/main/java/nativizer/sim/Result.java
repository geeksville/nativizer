package nativizer.sim;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;

/**
 * Per-subsystem PASS/FAIL/SKIP bookkeeping plus the machine-readable summary.
 *
 * <p>A FAIL only fails the run when that subsystem is "required" (see
 * {@link NecesseSim.Options#required()}); optional failures are reported as
 * WARN so the harness sees the truth without the run becoming red.
 */
public final class Result {

    public enum Status { PASS, FAIL, SKIP }

    public static final class Item {
        public final Status status;
        public final String detail;

        Item(Status status, String detail) {
            this.status = status;
            this.detail = detail;
        }
    }

    private final Map<String, Item> items = new LinkedHashMap<>();
    private boolean forcedFailure;

    public synchronized void forceFailure(String detail) {
        forcedFailure = true;
        items.put("run", new Item(Status.FAIL, detail));
    }

    public synchronized void pass(String name, String detail) {
        items.put(name, new Item(Status.PASS, detail));
    }

    public synchronized void fail(String name, String detail) {
        items.put(name, new Item(Status.FAIL, detail));
    }

    public synchronized void skip(String name, String detail) {
        items.put(name, new Item(Status.SKIP, detail));
    }

    public synchronized Map<String, Item> items() {
        return new LinkedHashMap<>(items);
    }

    /** Maps subsystem names to the process exit code a required failure produces. */
    public static int exitFor(String subsystem) {
        switch (subsystem) {
            case "env":
            case "classpath":
                return NecesseSim.EXIT_ENV;
            case "window":
                return NecesseSim.EXIT_WINDOW;
            case "gl":
                return NecesseSim.EXIT_GL;
            case "audio":
                return NecesseSim.EXIT_AUDIO;
            case "gamepad":
                return NecesseSim.EXIT_GAMEPAD;
            case "steam":
                return NecesseSim.EXIT_STEAM;
            case "extraction":
                return NecesseSim.EXIT_EXTRACTION;
            default:
                return NecesseSim.EXIT_FAIL;
        }
    }

    public synchronized int exitCode(Set<String> required) {
        for (Map.Entry<String, Item> entry : items.entrySet()) {
            if (entry.getValue().status == Status.FAIL && required.contains(entry.getKey())) {
                return exitFor(entry.getKey());
            }
        }
        return 0;
    }

    public synchronized String overall(Set<String> required) {
        if (forcedFailure) {
            return "FAIL";
        }
        boolean failed = false;
        boolean warned = false;
        for (Map.Entry<String, Item> entry : items.entrySet()) {
            if (entry.getValue().status != Status.FAIL) {
                continue;
            }
            if (required.contains(entry.getKey())) {
                failed = true;
            } else {
                warned = true;
            }
        }
        if (failed) {
            return "FAIL";
        }
        return warned ? "WARN" : "PASS";
    }

    public synchronized String toJson(Set<String> required, int exitCode, String[] argv) {
        StringBuilder sb = new StringBuilder(1024);
        sb.append('{');
        field(sb, "tool", "necesse-sim").append(',');
        field(sb, "appid", String.valueOf(NecesseSim.APPID)).append(',');
        field(sb, "timestamp", java.time.Instant.now().toString()).append(',');
        field(sb, "overall", overall(required)).append(',');
        field(sb, "exit", String.valueOf(exitCode)).append(',');
        field(sb, "arch", System.getProperty("os.arch")).append(',');
        field(sb, "java", System.getProperty("java.version")).append(',');
        field(sb, "javaHome", System.getProperty("java.home")).append(',');
        field(sb, "lwjgl", org.lwjgl.Version.getVersion()).append(',');
        sb.append("\"required\":[");
        boolean first = true;
        for (String name : required) {
            if (!first) {
                sb.append(',');
            }
            sb.append(quote(name));
            first = false;
        }
        sb.append("],");
        sb.append("\"argv\":[");
        for (int i = 0; i < argv.length; i++) {
            if (i > 0) {
                sb.append(',');
            }
            sb.append(quote(argv[i]));
        }
        sb.append("],");
        sb.append("\"subsystems\":{");
        first = true;
        for (Map.Entry<String, Item> entry : items.entrySet()) {
            if (!first) {
                sb.append(',');
            }
            sb.append(quote(entry.getKey())).append(':').append('{');
            field(sb, "status", entry.getValue().status.name()).append(',');
            field(sb, "detail", entry.getValue().detail == null ? "" : entry.getValue().detail);
            sb.append('}');
            first = false;
        }
        sb.append("}}");
        return sb.toString();
    }

    private static StringBuilder field(StringBuilder sb, String name, String value) {
        sb.append(quote(name)).append(':').append(quote(value));
        return sb;
    }

    static String quote(String value) {
        if (value == null) {
            return "null";
        }
        StringBuilder sb = new StringBuilder(value.length() + 2);
        sb.append('"');
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            switch (c) {
                case '"':
                    sb.append("\\\"");
                    break;
                case '\\':
                    sb.append("\\\\");
                    break;
                case '\n':
                    sb.append("\\n");
                    break;
                case '\r':
                    sb.append("\\r");
                    break;
                case '\t':
                    sb.append("\\t");
                    break;
                default:
                    if (c < 0x20) {
                        sb.append(String.format("\\u%04x", (int) c));
                    } else {
                        sb.append(c);
                    }
            }
        }
        sb.append('"');
        return sb.toString();
    }
}
