package nativizer.sim;

import org.lwjgl.glfw.GLFWErrorCallback;
import org.lwjgl.glfw.GLFWKeyCallback;
import org.lwjgl.glfw.GLFWVidMode;
import org.lwjgl.opengl.GL;
import org.lwjgl.opengl.GL20;
import org.lwjgl.system.MemoryStack;
import org.lwjgl.system.MemoryUtil;

import java.nio.IntBuffer;
import java.util.concurrent.locks.LockSupport;

import static org.lwjgl.glfw.GLFW.*;
import static org.lwjgl.opengl.GL11.*;
import static org.lwjgl.system.MemoryUtil.NULL;

/**
 * GLFW + OpenGL window test: animated scissor bars so Gamescope has something
 * moving to promote/scan out, plus renderer/version logging.
 */
final class RenderTest {

    private static GLFWErrorCallback errorCallback;
    private static GLFWKeyCallback keyCallback;
    private static boolean initialized;

    private RenderTest() {
    }

    static boolean initGlfw(SimLog log, Result result) {
        errorCallback = GLFWErrorCallback.create((code, description) ->
                log.err("glfw error 0x%x: %s", code,
                        description == 0 ? "(no description)" : MemoryUtil.memUTF8(description)));
        errorCallback.set();
        try {
            if (!glfwInit()) {
                result.fail("window", "glfwInit() failed");
                return false;
            }
        } catch (Throwable t) {
            result.fail("window", "glfwInit() threw " + t);
            return false;
        }
        log.out("GLFW: %s", glfwGetVersionString());
        initialized = true;
        return true;
    }

    static boolean isInitialized() {
        return initialized;
    }

    static void run(Options options, SimLog log, Result result) {
        long monitor = NULL;
        int width = 1280;
        int height = 720;
        if (options.fullscreen) {
            monitor = glfwGetPrimaryMonitor();
            GLFWVidMode mode = monitor == NULL ? null : glfwGetVideoMode(monitor);
            if (mode != null) {
                width = mode.width();
                height = mode.height();
            }
        }

        long window = glfwCreateWindow(width, height, "necesse-sim", monitor, NULL);
        if (window == NULL) {
            result.fail("window", "glfwCreateWindow(" + width + "x" + height + ") returned NULL");
            return;
        }

        keyCallback = GLFWKeyCallback.create((win, key, scancode, action, mods) -> {
            if (key == GLFW_KEY_ESCAPE && action == GLFW_PRESS) {
                glfwSetWindowShouldClose(win, true);
            }
        });
        glfwSetKeyCallback(window, keyCallback);
        glfwMakeContextCurrent(window);
        glfwSwapInterval(options.vsync ? 1 : 0);

        try {
            GL.createCapabilities();
        } catch (Throwable t) {
            result.fail("gl", "GL.createCapabilities() threw " + t);
            glfwDestroyWindow(window);
            return;
        }

        String vendor = glGetString(GL_VENDOR);
        String renderer = glGetString(GL_RENDERER);
        String version = glGetString(GL_VERSION);
        String glsl = glGetString(GL20.GL_SHADING_LANGUAGE_VERSION);
        log.out("GL_VENDOR=%s", vendor);
        log.out("GL_RENDERER=%s", renderer);
        log.out("GL_VERSION=%s", version);
        log.out("GL_SHADING_LANGUAGE_VERSION=%s", glsl);
        log.out("glGetError=%d", glGetError());

        if (version == null) {
            result.fail("gl", "no OpenGL context (glGetString(GL_VERSION) returned null)");
            glfwDestroyWindow(window);
            return;
        }
        result.pass("window", width + "x" + height
                + (monitor == NULL ? " windowed" : " fullscreen")
                + (options.vsync ? " vsync" : " no-vsync"));

        int[] fbWidth = {width};
        int[] fbHeight = {height};
        try (MemoryStack stack = MemoryStack.stackPush()) {
            IntBuffer w = stack.mallocInt(1);
            IntBuffer h = stack.mallocInt(1);
            glfwGetFramebufferSize(window, w, h);
            fbWidth[0] = Math.max(1, w.get(0));
            fbHeight[0] = Math.max(1, h.get(0));
        }
        glViewport(0, 0, fbWidth[0], fbHeight[0]);

        long start = System.nanoTime();
        long deadline = options.seconds <= 0
                ? Long.MAX_VALUE
                : start + (long) (options.seconds * 1_000_000_000L);
        long frameIndex = 0;
        long nextFpsMarker = 1_000_000_000L;
        while (!glfwWindowShouldClose(window) && System.nanoTime() < deadline) {
            glfwPollEvents();
            drawBars(frameIndex, fbWidth[0], fbHeight[0]);
            glfwSwapBuffers(window);
            frameIndex++;
            long now = System.nanoTime();
            long elapsedNs = now - start;
            if (elapsedNs >= nextFpsMarker) {
                double fps = frameIndex / (elapsedNs / 1_000_000_000.0);
                log.out("SIM_FPS %.1f", fps);
                nextFpsMarker += 1_000_000_000L;
            }
            if (options.fps > 0) {
                long target = start + frameIndex * 1_000_000_000L / options.fps;
                long sleep = target - now;
                if (sleep > 0) {
                    LockSupport.parkNanos(sleep);
                }
            }
            if (frameIndex % 30 == 0) {
                double fps = frameIndex / ((System.nanoTime() - start) / 1_000_000_000.0);
                glfwSetWindowTitle(window, String.format("necesse-sim | %s | %.1f fps", renderer, fps));
            }
        }

        double elapsed = (System.nanoTime() - start) / 1_000_000_000.0;
        double fps = elapsed > 0 ? frameIndex / elapsed : 0;
        log.out("rendered %d frames in %.3f s (%.1f fps)", frameIndex, elapsed, fps);
        result.pass("gl", renderer + " | " + version + " | " + frameIndex
                + " frames, " + String.format("%.1f", fps) + " fps");

        glfwDestroyWindow(window);
    }

    private static void drawBars(long frame, int width, int height) {
        final int bars = 8;
        glEnable(GL_SCISSOR_TEST);
        for (int i = 0; i < bars; i++) {
            int x = i * width / bars;
            glScissor(x, 0, width / bars, height);
            float pulse = (float) ((Math.sin(frame * 0.05 + i * 0.8) + 1.0) / 2.0);
            glClearColor(i / (float) bars, pulse, 1.0f - pulse, 1.0f);
            glClear(GL_COLOR_BUFFER_BIT);
        }
        glDisable(GL_SCISSOR_TEST);
    }

    static void shutdown() {
        if (!initialized) {
            return;
        }
        initialized = false;
        if (keyCallback != null) {
            keyCallback.free();
            keyCallback = null;
        }
        glfwTerminate();
        if (errorCallback != null) {
            errorCallback.free();
            errorCallback = null;
        }
    }
}


