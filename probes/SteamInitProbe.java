// SteamInitProbe.java -- Phase 0 Steamworks init probe for Necesse (AppID 1169040).
//
// Uses the game's own steamworks4j-1.10.2-FAIR.jar and lwjgl-3.4.1.jar.
// It mimics Necesse's GameSteamLibraryLoader and reports what SteamAPI.init()
// does in the current environment. Does not launch the game or write saves.
//
// Build (JDK lives inside the ubuntu-dev2 distrobox; use a home-shared output
// dir because the distrobox /tmp is private):
//   G=~/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/Necesse
//   mkdir -p ~/.cache/nj-steamprobe
//   distrobox enter ubuntu-dev2 -- javac \
//     -cp "$G/lib/steamworks4j-1.10.2-FAIR.jar:$G/lib/lwjgl-3.4.1.jar" \
//     -d ~/.cache/nj-steamprobe probes/SteamInitProbe.java
//
// Run:
//   (cd "$G" && SteamAppId=1169040 SteamGameId=1169040 \
//     ./jre/bin/java -cp "/var/home/$USER/.cache/nj-steamprobe:$G/lib/*" SteamInitProbe)
//
// Pass "norestart" as argv[0] to skip SteamAPI.restartAppIfNecessary, which is
// useful when testing the failure path with an isolated HOME.

import com.codedisaster.steamworks.SteamAPI;
import com.codedisaster.steamworks.SteamApps;
import com.codedisaster.steamworks.SteamID;
import com.codedisaster.steamworks.SteamLibraryLoader;
import com.codedisaster.steamworks.SteamUser;

public final class SteamInitProbe {
    private static final class Loader implements SteamLibraryLoader {
        @Override
        public void setLibraryPath(String path) {
            System.out.println("libraryPath=" + path);
            System.setProperty("org.lwjgl.librarypath", path);
        }

        @Override
        public boolean loadLibrary(String name) {
            try {
                org.lwjgl.system.Library.loadSystem("com.codedisaster.steamworks", name);
                System.out.println("loaded=" + name);
                return true;
            } catch (Throwable t) {
                System.err.println("load failed: " + name + ": " + t);
                return false;
            }
        }
    }

    public static void main(String[] args) throws Exception {
        boolean skipRestart = args.length > 0 && args[0].equals("norestart");
        System.out.println("java.home=" + System.getProperty("java.home"));
        System.out.println("isSteamRunning=" + SteamAPI.isSteamRunning(true));

        boolean loaded = SteamAPI.loadLibraries(new Loader());
        System.out.println("loadLibraries=" + loaded);

        if (!skipRestart) {
            boolean restart = SteamAPI.restartAppIfNecessary(1169040);
            System.out.println("restartAppIfNecessary=" + restart);
            if (restart) {
                System.out.println("done (restart requested)");
                return;
            }
        }

        SteamAPI.InitResult initResult = SteamAPI.initEx();
        System.out.println("initEx=" + initResult);
        boolean ok = SteamAPI.init();
        System.out.println("init=" + ok);

        if (ok) {
            try {
                SteamUser user = new SteamUser(null);
                SteamID id = user.getSteamID();
                System.out.println("steamID=" + (id == null ? "null" : id.getAccountID()));
                SteamApps apps = new SteamApps(null);
                System.out.println("appBuildId=" + apps.getAppBuildId());
                System.out.println("currentGameLanguage=" + apps.getCurrentGameLanguage());
            } catch (Throwable t) {
                t.printStackTrace();
            }
            SteamAPI.shutdown();
        }
        System.out.println("done");
    }
}
