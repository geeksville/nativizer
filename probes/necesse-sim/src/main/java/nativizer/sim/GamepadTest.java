package nativizer.sim;

import java.nio.ByteBuffer;
import java.nio.FloatBuffer;
import java.util.LinkedHashSet;
import java.util.Set;

import static org.lwjgl.glfw.GLFW.*;

/** Enumerates GLFW joysticks (Steam Input / InputPlumber virtual pads included). */
final class GamepadTest {

    private GamepadTest() {
    }

    static void run(SimLog log, Result result, boolean glfwReady, boolean required, double seconds) {
        log.out("== gamepad ==");
        if (!glfwReady) {
            result.skip("gamepad", "GLFW unavailable");
            return;
        }

        Set<Integer> seen = new LinkedHashSet<>();
        int present = 0;
        long deadline = System.nanoTime() + (long) (Math.max(0, seconds) * 1_000_000_000L);
        do {
            present = 0;
            for (int joystick = GLFW_JOYSTICK_1; joystick <= GLFW_JOYSTICK_LAST; joystick++) {
                if (!glfwJoystickPresent(joystick)) {
                    continue;
                }
                present++;
                if (!seen.add(joystick)) {
                    continue;
                }
                String name = glfwGetJoystickName(joystick);
                FloatBuffer axes = glfwGetJoystickAxes(joystick);
                ByteBuffer buttons = glfwGetJoystickButtons(joystick);
                boolean gamepad = glfwJoystickIsGamepad(joystick);
                log.out("joystick[%d] name=%s axes=%d buttons=%d gamepad=%s%s",
                        joystick,
                        name,
                        axes == null ? 0 : axes.remaining(),
                        buttons == null ? 0 : buttons.remaining(),
                        gamepad,
                        gamepad ? " (" + glfwGetGamepadName(joystick) + ")" : "");
            }
            if (seconds <= 0) {
                break;
            }
            try {
                Thread.sleep(250);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                break;
            }
        } while (System.nanoTime() < deadline);

        if (present > 0) {
            result.pass("gamepad", present + " device(s) present");
        } else if (required) {
            result.fail("gamepad", "no joystick/gamepad reported by GLFW");
        } else {
            result.skip("gamepad", "no joystick/gamepad reported by GLFW");
        }
    }
}
