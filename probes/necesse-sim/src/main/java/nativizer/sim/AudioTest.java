package nativizer.sim;

import org.lwjgl.BufferUtils;
import org.lwjgl.openal.AL;
import org.lwjgl.openal.AL10;
import org.lwjgl.openal.ALC;
import org.lwjgl.openal.ALC10;
import org.lwjgl.openal.ALCapabilities;
import org.lwjgl.openal.ALCCapabilities;

import java.nio.ByteBuffer;
import java.nio.IntBuffer;
import java.nio.ShortBuffer;

/** Opens a real OpenAL device and plays a short 440 Hz tone. */
final class AudioTest {

    private AudioTest() {
    }

    static void run(double seconds, SimLog log, Result result) {
        log.out("== OpenAL ==");
        long device = 0;
        long context = 0;
        try {
            log.out("ALC default device: %s",
                    ALC10.alcGetString(0, ALC10.ALC_DEFAULT_DEVICE_SPECIFIER));
            device = ALC10.alcOpenDevice((ByteBuffer) null);
            if (device == 0) {
                result.fail("audio", "alcOpenDevice() returned NULL");
                return;
            }
            log.out("ALC device: %s", ALC10.alcGetString(device, ALC10.ALC_DEVICE_SPECIFIER));

            ALCCapabilities alcCaps = ALC.createCapabilities(device);
            context = ALC10.alcCreateContext(device, (IntBuffer) null);
            if (context == 0) {
                result.fail("audio", "alcCreateContext() returned NULL");
                return;
            }
            ALC10.alcMakeContextCurrent(context);
            ALCapabilities alCaps = AL.createCapabilities(alcCaps);
            log.out("AL_VENDOR=%s", AL10.alGetString(AL10.AL_VENDOR));
            log.out("AL_RENDERER=%s", AL10.alGetString(AL10.AL_RENDERER));
            log.out("AL_VERSION=%s", AL10.alGetString(AL10.AL_VERSION));
            log.out("ALC_EFX=%s", alcCaps.ALC_EXT_EFX ? "supported" : "absent");

            int rate = 48000;
            int samples = Math.max(1, (int) (rate * Math.max(0.05, seconds)));
            ShortBuffer pcm = BufferUtils.createShortBuffer(samples);
            for (int i = 0; i < samples; i++) {
                double t = (double) i / rate;
                pcm.put((short) (Math.sin(2.0 * Math.PI * 440.0 * t) * 0.2 * Short.MAX_VALUE));
            }
            pcm.flip();

            int buffer = AL10.alGenBuffers();
            AL10.alBufferData(buffer, AL10.AL_FORMAT_MONO16, pcm, rate);
            int source = AL10.alGenSources();
            AL10.alSourcei(source, AL10.AL_BUFFER, buffer);
            AL10.alSourcePlay(source);
            log.out("playing %.2f s tone at %d Hz", seconds, rate);
            Thread.sleep((long) (seconds * 1000) + 50);
            int state = AL10.alGetSourcei(source, AL10.AL_SOURCE_STATE);
            AL10.alSourceStop(source);
            AL10.alDeleteSources(source);
            AL10.alDeleteBuffers(buffer);
            log.out("AL_SOURCE_STATE after play=%d (AL_PLAYING=%d AL_STOPPED=%d)",
                    state, AL10.AL_PLAYING, AL10.AL_STOPPED);
            result.pass("audio", AL10.alGetString(AL10.AL_RENDERER) + ", " + rate + " Hz mono");
        } catch (Throwable t) {
            log.err("audio failure: %s", t);
            result.fail("audio", t.toString());
        } finally {
            if (context != 0) {
                ALC10.alcMakeContextCurrent(0);
                ALC10.alcDestroyContext(context);
            }
            if (device != 0) {
                ALC10.alcCloseDevice(device);
            }
        }
    }
}
