public class HelloProbe {
    public static void main(String[] args) throws Exception {
        String line = "HELLO arch=" + System.getProperty("os.arch")
                + " jvm=" + System.getProperty("java.version")
                + " vm=" + System.getProperty("java.vm.name");
        System.out.println(line);
        System.out.flush();
        String out = System.getProperty("probe.out");
        if (out != null) {
            java.nio.file.Files.writeString(java.nio.file.Path.of(out), line + "\n",
                    java.nio.file.StandardOpenOption.CREATE,
                    java.nio.file.StandardOpenOption.APPEND);
            java.nio.file.Files.writeString(java.nio.file.Path.of(out), "DONE hello\n",
                    java.nio.file.StandardOpenOption.CREATE,
                    java.nio.file.StandardOpenOption.APPEND);
        }
    }
}
