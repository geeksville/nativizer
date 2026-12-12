import com.codedisaster.steamworks.SteamAPI;
import com.codedisaster.steamworks.SteamAPINetworkingDebugOutputHook;
import com.codedisaster.steamworks.SteamApps;
import com.codedisaster.steamworks.SteamAppsCallback;
import com.codedisaster.steamworks.SteamID;
import com.codedisaster.steamworks.SteamLibraryLoader;
import com.codedisaster.steamworks.SteamNetworkingMessage;
import com.codedisaster.steamworks.SteamNetworkingMessages;
import com.codedisaster.steamworks.SteamNetworkingMessagesCallback;
import com.codedisaster.steamworks.SteamNetworkingUtils;
import com.codedisaster.steamworks.SteamResult;
import com.codedisaster.steamworks.SteamUser;
import com.codedisaster.steamworks.SteamUtils;
import com.codedisaster.steamworks.SteamUtilsCallback;

import java.nio.ByteBuffer;

/**
 * NetworkingProbe exercises the FAIR-only JNI entry points that the ARM64
 * {@code libsteamworks4j.so} implements for Necesse: SteamApps callback,
 * SteamNetworkingUtils debug hook, and SteamNetworkingMessages.
 *
 * <p>Run on the target with a real Steam client:
 * <pre>
 * java -cp steamworks4j-1.10.2-FAIR.jar:classes \
 *      -Dsteam.libs=/path/to/pair NetworkingProbe /path/to/pair
 * </pre>
 */
public final class NetworkingProbe {

    private static String libraryDir = ".";

    private NetworkingProbe() {
    }

    static final class Loader implements SteamLibraryLoader {
        @Override
        public void setLibraryPath(String path) {
            // Not needed: loadLibrary uses absolute paths.
        }

        @Override
        public boolean loadLibrary(String name) {
            try {
                System.load(libraryDir + "/" + System.mapLibraryName(name));
                System.err.println("loaded " + name);
                return true;
            } catch (Throwable t) {
                System.err.println("load " + name + " failed: " + t);
                return false;
            }
        }
    }

    public static void main(String[] args) throws Exception {
        if (args.length > 0) {
            libraryDir = args[0];
        } else if (System.getProperty("steam.libs") != null) {
            libraryDir = System.getProperty("steam.libs");
        }

        SteamAPI.loadLibraries(new Loader());
        System.err.println("init=" + SteamAPI.init());

        SteamUser user = new SteamUser(null);
        SteamID self = user.getSteamID();
        System.err.println("steamID valid=" + self.isValid()
                + " accountID=" + (self.isValid() ? self.getAccountID() : 0));

        SteamApps apps = new SteamApps(new SteamAppsCallback() {
            @Override
            public void onDLCInstalled(int appID) {
                System.err.println("callback: onDLCInstalled(" + appID + ")");
            }
        });
        System.err.println("app build=" + apps.getAppBuildId()
                + " language=" + apps.getCurrentGameLanguage());

        SteamNetworkingUtils utils = new SteamNetworkingUtils();
        utils.setDebugOutputHook(
                SteamNetworkingUtils.SteamNetworkingSocketsDebugOutputType.Warning,
                new SteamAPINetworkingDebugOutputHook() {
                    @Override
                    public void onDebugOutput(int type, String message) {
                        System.err.println("callback: debug[" + type + "] " + message);
                    }
                });
        System.err.println("debug hook enabled");
        utils.setDebugOutputHook(
                SteamNetworkingUtils.SteamNetworkingSocketsDebugOutputType.Warning, null);
        System.err.println("debug hook disabled");

        // FAIR gamepad text input: no keyboard session is open, so the length is
        // 0 and the read returns null; this exercises the reconstructed natives.
        SteamUtils steamUtils = new SteamUtils(new SteamUtilsCallback() {
        });
        System.err.println("gamepadTextLength=" + steamUtils.getEnteredGamepadTextLength());
        System.err.println("gamepadText=" + steamUtils.getEnteredGamepadTextInput(32));
        steamUtils.dispose();

        SteamNetworkingMessages messages = new SteamNetworkingMessages(
                new SteamNetworkingMessagesCallback() {
                    @Override
                    public void onSteamNetworkingMessagesSessionRequest(SteamID who) {
                        System.err.println("callback: session request from " + who.getAccountID());
                    }

                    @Override
                    public void onSteamNetworkingMessagesSessionFailed(SteamID who) {
                        System.err.println("callback: session failed with " + who.getAccountID());
                    }
                });

        ByteBuffer payload = ByteBuffer.allocateDirect(4);
        payload.put(new byte[] {1, 2, 3, 4}).flip();
        SteamResult sent = messages.sendMessageToUser(
                self, payload, SteamNetworkingMessages.SendFlag.Reliable, 0);
        System.err.println("sendToSelf=" + sent);

        SteamNetworkingMessage[] received = new SteamNetworkingMessage[4];
        int count = messages.receiveMessagesOnChannel(0, received, received.length);
        System.err.println("receiveMessagesOnChannel=" + count);
        for (int i = 0; i < count; i++) {
            System.err.println("  message size=" + received[i].size
                    + " channel=" + received[i].channel
                    + " data=" + received[i].data.remaining());
            received[i].free();
        }

        System.err.println("closeSession=" + messages.closeSessionWithUser(self));
        System.err.println("closeChannel=" + messages.closeChannelWithUser(self, 0));
        System.err.println("acceptSession=" + messages.acceptSessionWithUser(self));

        messages.dispose();
        utils.dispose();
        apps.dispose();
        SteamAPI.shutdown();
        System.err.println("done");
    }
}
