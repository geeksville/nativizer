import java.lang.reflect.Constructor;
import java.lang.reflect.Method;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

/**
 * Headless probe for the *native/JNI boundary* of Eden Crafters.
 *
 * The game is a Windows Java app whose crash is reported at
 * {@code SteamAPI.runCallbacks} ("Couldn't retrieve callback method"), and the
 * same depot + DLLs work on x86-64 Proton - so the suspect is the emulation of
 * the boundary (guest x86-64 -> arm64ec wine/JNI), not the game. This probe
 * drives that boundary with no window, no game code and no clicks: it loads the
 * depot's own steamworks4j JNI from {@code libs}, registers callback adapters,
 * calls {@code runCallbacks()} in a loop, and also touches native surfaces
 * CpuProbe does not (JAR/ZIP reads, file IO, mmap, threads, StackOverflowError,
 * System.gc()).
 *
 * Run with the working directory = the game directory and
 * {@code -Dprobe.out=Z:/.../steam.txt} (the guest's stdout is unreachable).
 */
public class SteamProbe {
    private static final String OUT = System.getProperty("probe.out");
    private static int failures;

    private static void emit(String line) {
        System.out.println(line);
        if (OUT != null) {
            try {
                Files.writeString(Path.of(OUT), line + "\n",
                        StandardOpenOption.CREATE, StandardOpenOption.APPEND);
            } catch (Throwable t) {
                System.out.println("emit failed: " + t);
            }
        }
    }

    private static void fail(String line) {
        failures++;
        emit(line);
    }

    private static void trace(String what, Throwable t) {
        fail(what + " -> " + t);
        for (StackTraceElement element : t.getStackTrace()) {
            emit("    at " + element);
        }
        Throwable cause = t.getCause();
        while (cause != null) {
            emit("    caused by " + cause);
            cause = cause.getCause();
        }
    }

    private static Method findStatic(Class<?> owner, String name, Class<?>... params) {
        try {
            return owner.getMethod(name, params);
        } catch (Throwable t) {
            return null;
        }
    }

    /** The depot's own Steamworks JNI: load + init + runCallbacks, like the game. */
    private static void steamworks() {
        Class<?> api;
        try {
            api = Class.forName("com.codedisaster.steamworks.SteamAPI");
        } catch (Throwable t) {
            fail("SteamAPI class not found: " + t);
            return;
        }
        emit("SteamAPI from " + api.getProtectionDomain().getCodeSource());
        for (Method method : api.getMethods()) {
            if (method.getDeclaringClass() == api) {
                emit("  api " + method.getName() + java.util.Arrays.toString(method.getParameterTypes()));
            }
        }

        Method loadString = findStatic(api, "loadLibraries", String.class);
        Method loadNone = findStatic(api, "loadLibraries");
        try {
            if (loadString != null) {
                loadString.invoke(null, "libs");
            } else if (loadNone != null) {
                loadNone.invoke(null);
            } else {
                fail("no loadLibraries overload found");
            }
            emit("loadLibraries ok");
        } catch (Throwable t) {
            trace("loadLibraries", t);
        }

        try {
            Method running = findStatic(api, "isSteamRunning");
            if (running != null) {
                emit("isSteamRunning=" + running.invoke(null));
            }
        } catch (Throwable t) {
            fail("isSteamRunning failed: " + t);
        }

        try {
            Method init = findStatic(api, "init");
            if (init != null) {
                emit("init=" + init.invoke(null));
            } else {
                Method initEx = findStatic(api, "initEx");
                emit("initEx=" + (initEx == null ? "absent" : initEx.invoke(null)));
            }
        } catch (Throwable t) {
            trace("init", t);
        }

        Object userStats = register("SteamUserStats", "SteamUserStatsCallback");
        register("SteamUser", "SteamUserCallback");
        register("SteamApps", "SteamAppsCallback");
        register("SteamNetworkingSockets", "SteamNetworkingSocketsCallback");
        register("SteamNetworkingMessages", "SteamNetworkingMessagesCallback");

        if (userStats != null) {
            try {
                Method request = userStats.getClass().getMethod("requestCurrentStats");
                emit("requestCurrentStats=" + request.invoke(userStats));
            } catch (Throwable t) {
                trace("requestCurrentStats", t);
            }
        }

        Method runCallbacks = findStatic(api, "runCallbacks");
        if (runCallbacks == null) {
            fail("no runCallbacks found");
        } else {
            for (int i = 0; i < 600; i++) {
                try {
                    runCallbacks.invoke(null);
                } catch (Throwable t) {
                    if (failures < 6) {
                        trace("runCallbacks[" + i + "]", t);
                    } else if (failures == 6) {
                        fail("runCallbacks: further failures suppressed");
                    }
                    break;
                }
                if (i % 100 == 0) {
                    emit("runCallbacks ok at " + i);
                }
                try {
                    Thread.sleep(10);
                } catch (Throwable ignored) {
                    // ignore
                }
            }
        }

        try {
            Method shutdown = findStatic(api, "shutdown");
            if (shutdown != null) {
                shutdown.invoke(null);
                emit("shutdown ok");
            }
        } catch (Throwable t) {
            fail("shutdown failed: " + t);
        }
    }

    /** Instantiate the owner class with a no-op adapter from the same package. */
    private static Object register(String ownerName, String callbackName) {
        String pkg = "com.codedisaster.steamworks.";
        try {
            Class<?> callback = Class.forName(pkg + callbackName);
            Class<?> adapter = Class.forName(pkg + callbackName + "Adapter");
            Object listener = adapter.getDeclaredConstructor().newInstance();
            Class<?> owner = Class.forName(pkg + ownerName);
            Constructor<?> ctor = owner.getConstructor(callback);
            Object instance = ctor.newInstance(listener);
            emit(ownerName + " constructed via " + callbackName + "Adapter");
            return instance;
        } catch (Throwable t) {
            fail(ownerName + " registration failed: " + t.getClass().getSimpleName() + " " + t.getMessage());
            return null;
        }
    }

    /** Native-boundary surfaces the CPU/JIT probe does not cover. */
    private static void boundary(String jarPath) {
        try (ZipFile zip = new ZipFile(jarPath)) {
            int count = 0;
            long bytes = 0;
            var entries = zip.entries();
            while (entries.hasMoreElements() && count < 400) {
                ZipEntry entry = entries.nextElement();
                if (entry.isDirectory()) {
                    continue;
                }
                try (var stream = zip.getInputStream(entry)) {
                    byte[] data = stream.readAllBytes();
                    bytes += data.length;
                    count++;
                }
            }
            emit("zip entries read=" + count + " bytes=" + bytes);
        } catch (Throwable t) {
            trace("zip", t);
        }

        try {
            Path tmp = Path.of(System.getProperty("probe.tmpdir", "."), "probe-io-test.bin");
            byte[] payload = new byte[1 << 20];
            for (int i = 0; i < payload.length; i++) {
                payload[i] = (byte) (i * 31);
            }
            Files.write(tmp, payload);
            byte[] back = Files.readAllBytes(tmp);
            emit("io write/read equal=" + java.util.Arrays.equals(payload, back) + " len=" + back.length);
            try (var channel = java.nio.channels.FileChannel.open(tmp,
                    java.nio.file.StandardOpenOption.READ,
                    java.nio.file.StandardOpenOption.WRITE)) {
                var mapped = channel.map(java.nio.channels.FileChannel.MapMode.READ_WRITE, 0, 1 << 16);
                mapped.put(0, (byte) 0x5a);
                emit("mmap write ok first=" + mapped.get(0));
            }
            Files.deleteIfExists(tmp);
        } catch (Throwable t) {
            trace("io", t);
        }

        try {
            recurse(0);
            fail("expected StackOverflowError");
        } catch (StackOverflowError expected) {
            emit("stack overflow handled ok");
        } catch (Throwable t) {
            trace("recurse", t);
        }

        try {
            Thread[] threads = new Thread[6];
            final long[] sums = new long[threads.length];
            for (int i = 0; i < threads.length; i++) {
                final int id = i;
                threads[i] = new Thread(() -> {
                    long sum = 0;
                    for (int n = 0; n < 200000; n++) {
                        sum += (n * (id + 1)) ^ (n >>> 3);
                    }
                    sums[id] = sum;
                }, "probe-" + i);
                threads[i].start();
            }
            for (Thread thread : threads) {
                thread.join(60000);
            }
            long total = 0;
            for (long value : sums) {
                total += value;
            }
            emit("threads ok total=" + total);
        } catch (Throwable t) {
            trace("threads", t);
        }

        try {
            for (int i = 0; i < 40; i++) {
                byte[] garbage = new byte[1 << 20];
                garbage[0] = (byte) i;
            }
            System.gc();
            emit("gc ok free=" + Runtime.getRuntime().freeMemory());
        } catch (Throwable t) {
            trace("gc", t);
        }
    }

    private static long recurse(int depth) {
        if (depth > 100000) {
            throw new StackOverflowError();
        }
        long[] spill = new long[64];
        spill[0] = depth * 2654435761L + recurse(depth + 1);
        return spill[0];
    }

    public static void main(String[] args) throws Exception {
        emit("PROBE start");
        emit("cwd=" + new java.io.File(".").getAbsolutePath());
        emit("arch=" + System.getProperty("os.arch") + " jvm=" + System.getProperty("java.version")
                + " vm=" + System.getProperty("java.vm.name"));
        String jarPath = args.length > 0 ? args[0] : "AlchemistPGjar";
        boundary(jarPath);
        steamworks();
        emit("PROBE end failures=" + failures);
    }
}
