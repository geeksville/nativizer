package nativizer.sim;

import java.io.IOException;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;

/**
 * Timestamped console + file logger.
 *
 * <p>Lines are flushed immediately: fault-injection modes can hang the process
 * on purpose, and the harness must still be able to read the log.
 */
public final class SimLog implements AutoCloseable {

    private static final DateTimeFormatter TS = DateTimeFormatter.ofPattern("HH:mm:ss.SSS");

    private final PrintWriter file;
    private final Path path;

    public SimLog(Path path) throws IOException {
        this.path = path;
        Files.createDirectories(path.toAbsolutePath().getParent());
        this.file = new PrintWriter(Files.newBufferedWriter(path, StandardCharsets.UTF_8,
                StandardOpenOption.CREATE, StandardOpenOption.TRUNCATE_EXISTING), true);
    }

    public Path path() {
        return path;
    }

    public synchronized void out(String format, Object... args) {
        emit("", format, args);
    }

    public synchronized void err(String format, Object... args) {
        emit("ERR ", format, args);
    }

    private void emit(String prefix, String format, Object... args) {
        String message = args.length == 0 ? format : String.format(format, args);
        String line = "[" + TS.format(LocalDateTime.now()) + "] " + prefix + message;
        System.out.println(line);
        file.println(line);
    }

    public synchronized void flush() {
        file.flush();
        System.out.flush();
    }

    @Override
    public synchronized void close() {
        file.flush();
        file.close();
    }
}
