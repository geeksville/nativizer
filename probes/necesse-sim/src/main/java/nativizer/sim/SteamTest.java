package nativizer.sim;

import com.codedisaster.steamworks.SteamAPI;
import com.codedisaster.steamworks.SteamApps;
import com.codedisaster.steamworks.SteamID;
import com.codedisaster.steamworks.SteamLibraryLoader;
import com.codedisaster.steamworks.SteamUGC;
import com.codedisaster.steamworks.SteamUser;
import com.codedisaster.steamworks.SteamUserStats;

/**
 * Steamworks startup path, mirroring Necesse's {@code GameSteamLibraryLoader}
 * and {@code SteamPlatform.initialize()} exactly: loadLibraries,
 * restartAppIfNecessary(1169040), initEx/init, then the startup readout the
 * game itself performs (SteamID, build id, language, stats, UGC).
 */
final class SteamTest {

    private SteamTest() {
    }

    static final class Loader implements SteamLibraryLoader {
        private final SimLog log;

        Loader(SimLog log) {
            this.log = log;
        }

        @Override
        public void setLibraryPath(String path) {
            log.out("steam loader: setLibraryPath(%s) -> org.lwjgl.librarypath", path);
            System.setProperty("org.lwjgl.librarypath", path);
        }

        @Override
        public boolean loadLibrary(String name) {
            try {
                org.lwjgl.system.Library.loadSystem("com.codedisaster.steamworks", name);
                log.out("steam loader: loaded %s", name);
                return true;
            } catch (Throwable t) {
                log.err("steam loader: failed to load %s: %s", name, t);
                return false;
            }
        }
    }

    static void run(SimLog log, Result result, boolean skipRestart) {
        log.out("== steamworks ==");
        try {
            log.out("SteamAPI.isSteamRunning(true)=%s", SteamAPI.isSteamRunning(true));
        } catch (Throwable t) {
            log.out("SteamAPI.isSteamRunning(true) threw (expected in some setups): %s", t);
        }

        try {
            boolean loaded = SteamAPI.loadLibraries(new Loader(log));
            log.out("SteamAPI.loadLibraries=%s", loaded);
            if (!loaded) {
                result.fail("steam", "loadLibraries() returned false (JNI natives missing or wrong arch)");
                return;
            }

            if (!skipRestart) {
                boolean restart = SteamAPI.restartAppIfNecessary(NecesseSim.APPID);
                log.out("SteamAPI.restartAppIfNecessary(%d)=%s", NecesseSim.APPID, restart);
                if (restart) {
                    result.skip("steam", "Steam requested a relaunch from the Steam client");
                    return;
                }
            }

            SteamAPI.InitResult initEx = SteamAPI.initEx();
            log.out("SteamAPI.initEx=%s", initEx);
            boolean ok = SteamAPI.init();
            log.out("SteamAPI.init=%s", ok);
            if (!ok) {
                result.fail("steam", "init() returned false (initEx=" + initEx + ")");
                return;
            }

            readout(log);
            SteamAPI.shutdown();
            result.pass("steam", "init ok, initEx=" + initEx);
        } catch (Throwable t) {
            log.err("steamworks failure: %s", t);
            result.fail("steam", t.toString());
        }
    }

    private static void readout(SimLog log) {
        SteamUser user = new SteamUser(null);
        SteamID id = user.getSteamID();
        log.out("SteamUser.getSteamID=%s accountID=%d", id, id == null ? -1 : id.getAccountID());

        SteamApps apps = new SteamApps(null);
        log.out("SteamApps.isSubscribed=%s", apps.isSubscribed());
        log.out("SteamApps.getAppBuildId=%d", apps.getAppBuildId());
        log.out("SteamApps.getCurrentGameLanguage=%s", apps.getCurrentGameLanguage());

        SteamUserStats stats = new SteamUserStats(null);
        int achievements = stats.getNumAchievements();
        log.out("SteamUserStats.getNumAchievements=%d", achievements);
        if (achievements > 0) {
            log.out("SteamUserStats.getAchievementName(0)=%s", stats.getAchievementName(0));
        }

        SteamUGC ugc = new SteamUGC(null);
        log.out("SteamUGC.getNumSubscribedItems=%d", ugc.getNumSubscribedItems());

        stats.dispose();
        ugc.dispose();
        apps.dispose();
        user.dispose();
    }

    /**
     * Reproduces the real failure mode: init=false, the "steamfailed" dialog,
     * and a process that never exits. Returns the exit code for the
     * non-hanging variant.
     */
    static int simulateInitFailure(String mode, SimLog log) {
        log.out("== steamworks (simulated failure) ==");
        log.out("(DEBUG) Initializing SteamPlatform");
        log.out("[S_API] SteamAPI_Init(): Failed to load module 'steamclient.so'");
        log.err("Could not load platform");
        log.out("SIM_FAULT steam-init-fail mode=%s", mode);
        if ("exit".equals(mode)) {
            log.flush();
            return NecesseSim.EXIT_STEAM;
        }
        log.out("SIM_FAULT hanging to mimic the steamfailed dialog (kill me)");
        log.flush();
        while (true) {
            try {
                Thread.sleep(60_000L);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                return NecesseSim.EXIT_STEAM;
            }
        }
    }
}
