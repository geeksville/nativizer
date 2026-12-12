# libs/

Local, uncommitted jars for `necesse-sim`.

`steamworks4j-1.10.2-FAIR.jar` is a custom Fair build that is not published on
Maven Central, and it contains Valve's redistributable `libsteam_api.so`. Do not
commit it.

To use it here:

```bash
cp "$HOME/.steam/steam/steamapps/common/Necesse/lib/steamworks4j-1.10.2-FAIR.jar" \
   probes/necesse-sim/libs/
```

The Gradle build also auto-detects the jar from an installed game, or from
`-PnecesseDir=<install>` / `$NECESSE_DIR`.
