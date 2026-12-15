import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.TreeMap;
import java.util.concurrent.atomic.AtomicLong;
import java.util.zip.CRC32;

/**
 * Deterministic CPU/JIT conformance probe for FEX debugging.
 *
 * Prints one {@code SECTION <name> crc=<hex>} line per section and a final
 * {@code TOTAL crc=<hex>}. Run it on the native ARM64 JVM and on the same x86-64
 * JVM build through FEX/wine, then diff the output: a difference is silent
 * mis-emulation, and the differing section narrows where to look.
 *
 * Deliberately free of anything non-deterministic (no time, no identity hash,
 * no HashMap iteration order).
 */
public class CpuProbe {
    private static long total;
    private static final String OUT_PATH = System.getProperty("probe.out");
    private static final StringBuilder BUFFER = new StringBuilder();

    /** Print to stdout *and* append to the file named by -Dprobe.out.
     *  stdout is not reachable through the Proton/wine launch chain, so the
     *  file is the only reliable channel; it is appended per line so a crash
     *  still leaves everything printed so far. */
    private static void emit(String line) {
        System.out.println(line);
        BUFFER.append(line).append('\n');
        if (OUT_PATH != null) {
            try {
                java.nio.file.Files.writeString(java.nio.file.Path.of(OUT_PATH), line + "\n",
                        java.nio.file.StandardOpenOption.CREATE,
                        java.nio.file.StandardOpenOption.APPEND);
            } catch (Exception e) {
                System.out.println("emit failed: " + e);
            }
        }
    }

    private static void section(String name, CRC32 crc) {
        long value = crc.getValue();
        total = total * 31 + value;
        emit("SECTION " + name + " crc=" + Long.toHexString(value));
    }

    private static void feed(CRC32 crc, long value) {
        for (int shift = 56; shift >= 0; shift -= 8) {
            crc.update((int) ((value >>> shift) & 0xff));
        }
    }

    private static void intAlu() {
        CRC32 crc = new CRC32();
        int a = 0x12345678, b = 0x9e3779b9;
        for (int i = 0; i < 200000; i++) {
            a = a * 1103515245 + 12345;
            b ^= (a >>> 7) | (a << 25);
            b += Integer.rotateLeft(a, i & 31);
            a -= Integer.rotateRight(b, (i * 7) & 31);
            if ((i & 1023) == 0) {
                a = Integer.reverseBytes(a);
            }
            b = Integer.numberOfLeadingZeros(a) + Integer.bitCount(b);
        }
        feed(crc, a);
        feed(crc, b);
        feed(crc, Integer.divideUnsigned(a, 97));
        feed(crc, Integer.remainderUnsigned(b, 1013));
        section("int_alu", crc);
    }

    private static void longAlu() {
        CRC32 crc = new CRC32();
        long a = 0x123456789abcdefL, b = 0x0fedcba987654321L;
        for (int i = 0; i < 200000; i++) {
            a = a * 6364136223846793005L + 1442695040888963407L;
            b ^= Long.rotateLeft(a, i & 63);
            b += Long.rotateRight(a, (i * 13) & 63);
        }
        feed(crc, a);
        feed(crc, b);
        feed(crc, Math.multiplyHigh(a, b));
        feed(crc, Long.divideUnsigned(a, 1000003));
        feed(crc, Long.numberOfTrailingZeros(b));
        section("long_alu", crc);
    }

    private static void doubleMath() {
        CRC32 crc = new CRC32();
        double acc = 0.0;
        for (int i = 1; i < 60000; i++) {
            double x = i * 0.001;
            acc += Math.sqrt(x) * x - x / (i + 1.0);
            acc += Math.fma(x, x, -x);
            acc = Math.copySign(acc, x - 3.0);
            acc += Math.abs(x - 1.0) * Math.min(x, 2.0) + Math.max(-x, 0.5);
            acc -= Math.rint(x) + Math.floor(x) + Math.ceil(-x);
        }
        feed(crc, Double.doubleToRawLongBits(acc));
        feed(crc, Double.doubleToRawLongBits(Math.rint(acc)));
        feed(crc, Double.doubleToRawLongBits(Math.nextUp(Math.sqrt(Math.abs(acc)))));
        section("double_math", crc);
    }

    /** Advisory only: these go through each platform's libm, so a mismatch here
     *  is not necessarily an emulation bug (and is excluded from TOTAL). */
    private static void libmAdvisory() {
        CRC32 crc = new CRC32();
        double acc = 0.0;
        for (int i = 1; i < 40000; i++) {
            double x = i * 0.001;
            acc += Math.sin(x) + Math.cos(x) + Math.tan(x / 4);
            acc += Math.pow(1.0 + 1.0 / i, i) - Math.exp(1.0 / i);
            acc += Math.atan2(x, i) - Math.log1p(x) + Math.cbrt(x);
        }
        feed(crc, Double.doubleToRawLongBits(acc));
        emit("ADVISORY libm crc=" + Long.toHexString(crc.getValue())
                + " acc=" + Double.doubleToRawLongBits(acc));
    }


    private static void floatMath() {
        CRC32 crc = new CRC32();
        float acc = 0f;
        for (int i = 1; i < 60000; i++) {
            float x = i * 0.01f;
            acc += (float) Math.sqrt(x) * x - x / (i + 1f);
            acc = Math.copySign(acc, x - 3f);
            acc += Math.abs(x - 1f) * Math.min(x, 2f) + Math.max(-x, 0.5f);
        }
        feed(crc, Float.floatToRawIntBits(acc));
        feed(crc, Float.floatToRawIntBits(Math.nextDown(Math.abs(acc))));
        section("float_math", crc);
    }

    private static void stringOps() {
        CRC32 crc = new CRC32();
        StringBuilder builder = new StringBuilder();
        for (int i = 0; i < 20000; i++) {
            builder.setLength(0);
            builder.append("value=").append(i).append('/').append(Integer.toString(i * 3 + 1, 36));
            String text = builder.toString();
            crc.update(text.hashCode());
            crc.update(text.substring(text.indexOf('=') + 1, Math.min(text.length(), 12)).hashCode());
            if ((i & 255) == 0) {
                crc.update(String.format(java.util.Locale.ROOT, "%08x:%s", i, Integer.toString(i, 36)).hashCode());
            }
            switch ((i & 3)) {
                case 0: crc.update("alpha".hashCode()); break;
                case 1: crc.update("beta".hashCode()); break;
                case 2: crc.update("gamma".hashCode()); break;
                default: crc.update("delta".hashCode()); break;
            }
        }
        crc.update("Unicode \u4e2d\u6587 \ud83d\ude00".getBytes(java.nio.charset.StandardCharsets.UTF_8).length);
        section("string_ops", crc);
    }

    private static void arrayOps() {
        CRC32 crc = new CRC32();
        int[] source = new int[4096];
        int[] dest = new int[4096];
        String[] names = new String[64];
        for (int i = 0; i < source.length; i++) {
            source[i] = (int) ((i * 2654435761L) ^ (i << 7));
        }
        for (int i = 0; i < names.length; i++) {
            names[i] = Integer.toString(i * 7919, 36);
        }
        for (int round = 0; round < 200; round++) {
            System.arraycopy(source, 0, dest, 0, source.length);
            Arrays.sort(dest, 0, 512);
            feed(crc, Arrays.binarySearch(dest, 0, 512, source[7]));
            feed(crc, Arrays.equals(source, dest) ? 1 : 0);
            long sum = 0;
            for (int value : dest) {
                sum += value;
            }
            feed(crc, sum);
        }
        String[] copies = Arrays.copyOf(names, names.length);
        Arrays.sort(copies);
        crc.update(String.join(",", copies).hashCode());
        section("array_ops", crc);
    }

    private static void branchAndSwitch() {
        CRC32 crc = new CRC32();
        int acc = 0;
        for (int i = 0; i < 300000; i++) {
            switch (i & 7) {
                case 0: acc += i; break;
                case 1: acc ^= i; break;
                case 2: acc -= i >> 1; break;
                case 3: acc += Integer.rotateLeft(i, 3); break;
                case 4: acc = acc > 0 ? acc - 1 : acc + 1; break;
                case 5: acc += (i & 1) == 0 ? 3 : 5; break;
                case 6: acc ^= acc << 1; break;
                default: acc += ~i; break;
            }
            if (acc == 0xdeadbeef) {
                acc = 1;
            }
        }
        feed(crc, acc);
        section("branch_switch", crc);
    }

    private interface Shape { long area(); }

    private static final class Square implements Shape {
        final long side;
        Square(long side) { this.side = side; }
        public long area() { return side * side; }
    }

    private static final class Rect implements Shape {
        final long w, h;
        Rect(long w, long h) { this.w = w; this.h = h; }
        public long area() { return w * h; }
    }

    private static void polymorphicCalls() {
        CRC32 crc = new CRC32();
        Shape[] shapes = new Shape[256];
        for (int i = 0; i < shapes.length; i++) {
            shapes[i] = (i & 1) == 0 ? new Square(i + 1) : new Rect(i, i + 2);
        }
        long acc = 0;
        for (int round = 0; round < 40000; round++) {
            Shape shape = shapes[round & 255];
            acc += shape.area();
            if (shape instanceof Square square) {
                acc += square.side;
            } else if (shape instanceof Rect rect) {
                acc -= rect.h;
            }
        }
        feed(crc, acc);
        section("poly_calls", crc);
    }

    private static void collections() {
        CRC32 crc = new CRC32();
        LinkedHashMap<Integer, String> linked = new LinkedHashMap<>();
        TreeMap<Integer, Long> sorted = new TreeMap<>();
        ArrayList<Integer> list = new ArrayList<>();
        for (int i = 0; i < 4096; i++) {
            int key = (int) ((i * 2654435761L) >>> 20);
            linked.put(key, Integer.toString(key, 36));
            sorted.merge(key, (long) i * key, Long::sum);
            list.add(key);
        }
        for (var entry : linked.entrySet()) {
            crc.update(entry.getValue().hashCode());
        }
        for (var entry : sorted.entrySet()) {
            feed(crc, entry.getValue());
        }
        feed(crc, list.stream().mapToLong(Integer::longValue).sum());
        feed(crc, list.stream().filter(v -> (v & 1) == 0).count());
        section("collections", crc);
    }

    private static void crypto() throws Exception {
        CRC32 crc = new CRC32();
        byte[] data = new byte[65536];
        for (int i = 0; i < data.length; i++) {
            data[i] = (byte) (i * 31 + (i >> 3));
        }
        MessageDigest sha = MessageDigest.getInstance("SHA-256");
        MessageDigest md5 = MessageDigest.getInstance("MD5");
        javax.crypto.Cipher aes = javax.crypto.Cipher.getInstance("AES/CBC/NoPadding");
        byte[] keyBytes = new byte[32];
        for (int i = 0; i < 32; i++) {
            keyBytes[i] = (byte) (i * 7 + 1);
        }
        byte[] iv = new byte[16];
        aes.init(javax.crypto.Cipher.ENCRYPT_MODE,
                new javax.crypto.spec.SecretKeySpec(keyBytes, "AES"),
                new javax.crypto.spec.IvParameterSpec(iv));
        for (int round = 0; round < 16; round++) {
            crc.update(data);
            crc.update(sha.digest(data));
            crc.update(md5.digest(data));
            crc.update(aes.doFinal(data));
        }
        section("crypto", crc);
    }

    private static void threadsAndAtomics() throws Exception {
        CRC32 crc = new CRC32();
        AtomicLong atomic = new AtomicLong();
        long[] synchronizedCounter = new long[1];
        Object lock = new Object();
        List<Thread> threads = new ArrayList<>();
        for (int t = 0; t < 8; t++) {
            final int id = t;
            threads.add(new Thread(() -> {
                long local = 0;
                for (int i = 0; i < 200000; i++) {
                    atomic.incrementAndGet();
                    local += (i * (id + 1)) ^ (i >>> 3);
                }
                synchronized (lock) {
                    synchronizedCounter[0] += local;
                }
            }));
        }
        for (Thread thread : threads) {
            thread.start();
        }
        for (Thread thread : threads) {
            thread.join();
        }
        feed(crc, atomic.get());
        feed(crc, synchronizedCounter[0]);
        section("threads_atomics", crc);
    }

    private static void gcChurn() {
        CRC32 crc = new CRC32();
        long checksum = 0;
        for (int round = 0; round < 400; round++) {
            byte[][] blocks = new byte[64][];
            for (int i = 0; i < blocks.length; i++) {
                blocks[i] = new byte[8192 + (i * 37)];
                Arrays.fill(blocks[i], (byte) (i + round));
                checksum += blocks[i][blocks[i].length - 1] & 0xff;
            }
        }
        feed(crc, checksum);
        section("gc_churn", crc);
    }

    private static void exceptions() {
        CRC32 crc = new CRC32();
        long acc = 0;
        for (int i = 0; i < 100000; i++) {
            try {
                if ((i & 3) == 0) {
                    throw new IllegalStateException("probe" + i);
                }
                acc += i;
            } catch (IllegalStateException expected) {
                acc += expected.getMessage().length();
            } finally {
                acc ^= 5;
            }
        }
        feed(crc, acc);
        section("exceptions", crc);
    }

    public static void main(String[] args) throws Exception {
        intAlu();
        longAlu();
        doubleMath();
        floatMath();
        stringOps();
        arrayOps();
        branchAndSwitch();
        polymorphicCalls();
        collections();
        crypto();
        threadsAndAtomics();
        gcChurn();
        exceptions();
        emit("TOTAL crc=" + Long.toHexString(total));
        emit("arch=" + System.getProperty("os.arch")
                + " jvm=" + System.getProperty("java.version")
                + " vm=" + System.getProperty("java.vm.name"));
        libmAdvisory();
        emit("DONE sections=13");
    }
}
