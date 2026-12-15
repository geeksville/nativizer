import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;

/** Self-test for ExitDumpAgent: exits from a nested call so the dump must show
 *  the exact {@code checkExit} stack (and produce exit status 7). */
public class ExitProbe {
    public static void main(String[] args) throws Exception {
        note("ExitProbe start pid=" + ProcessHandle.current().pid());
        exitFromHere();
    }

    private static void exitFromHere() throws Exception {
        note("calling System.exit(7)");
        System.exit(7);
        note("after exit (unreachable)");
    }

    private static void note(String text) throws Exception {
        System.out.println(text);
        String out = System.getProperty("probe.out");
        if (out != null) {
            Files.writeString(Path.of(out), text + "\n",
                    StandardOpenOption.CREATE, StandardOpenOption.APPEND);
        }
    }
}
