# Turnip driver benchmarks — system (`stable`) vs. Gungnir

Native Armada GPU-driver comparison, done with the same measurement harness as
`../doc/benchmarks.md` and the rules in
`../.clinerules/skills/benchmarking/SKILL.md`. One entry = one validated pair
on one device, same scene, same launch route, same duration.

## Results — Enshrouded (appid 1203620, build 27410447)

**Conclusion (2026-12-16): Gungnir is ~4 % — not worth it.** Two validated runs on
the Odin 3 (Armada `20261214.f3f57ca`), Steam Game Mode, `nativizer --observe
--ignore-start 120`, ~6 min each (252/201 steady sample rows):

| Metric | `user:armada-turnip` (vanilla Mesa 27) | `user:gungnir` (27 + Gungnir) | Δ |
| --- | --- | --- | --- |
| **FPS** | 30.8 | **32.1** | **+4.0 %** |
| Frame time | 32.5 ms | 31.3 ms | −3.7 % |
| Game RSS | 3613 MB | 2815 MB | −22 % |
| CPU / GPU temp | 92.1 / 82.5 °C | 92.2 / 82.8 °C | ~0 % |
| fps source / focus | gamescope / 1203620 (100 %) | gamescope / 1203620 (100 %) | — |
| complete | yes | yes | — |

- **+4 % is barely above the 3 % significance floor**, and the two runs' RSS differed
  **22 %** → the scenes/actions were not identical, so even this delta is shaky.
- The `stable` (Mesa 26.3.1) run was **skipped** — the picture was already clear.
- **Decision: stop porting Gungnir's patches verbatim** (Phase 4 closed). New
  direction: `recon/08-enshrouded-tuning-investigation.md` (game-targeted tuning).
- Raw reports: `artifacts/benchmarks/1203620/odin3/{user:armada-turnip,user:gungnir}/`.

**Why so small:** Gungnir is tuned for a Switch-emulator workload (thousands of
small occlusion-queried, vertex-heavy passes). Enshrouded likely isn't
driver-limited by those paths at all — possibly GPU-shader/bandwidth-bound (and
running at 92–98 °C, near throttling). Proving which is the job of Phase 6.

## Method (summary)

- **Axis compared:** Armada per-game `turnipDriver` = `user:armada-turnip` (vanilla
  Mesa `27.0.0-devel`) vs. `user:gungnir` (Mesa `27.0.0-devel` + Gungnir's portable
  hunks); `stable` (system Mesa 26.3.1) is the reference baseline.
- **Held constant:** the game, its buildid, the runtime (`nativizer --measure`
  native, or `--observe` FEX — pick one and keep it), the scene, resolution,
  in-game settings, and the launch route (Steam Game Mode, for `focus`/FPS).
- **Per run:** 300 s sampled + 30 s warm-up; alternate driver order across repeats
  to cancel thermal drift; report the median.
- **Record the driver identity** (`vulkaninfo` driver name + Turnip `tu-build-id`)
  and the `power_basis` for every run.
- Significance thresholds are the skill's (FPS/frame time 3 %, CPU/energy/power
  5 %, RAM 3 %, temps 2 %).

## Entry template

```markdown
## <Game> (appid <id>) <buildid>

### Odin 3 — Armada <version> / Snapdragon 8 Elite / Adreno 830

**<date> · nativizer <ver> · driver stable(Mesa 26.3.1) vs user:gungnir(Mesa 27.0-devel) · 300 s + 30 s · Steam Game Mode · runtime: <native|FEX>**

| Run | stable | user:gungnir |
| --- | --- | --- |
| mode | swap | swap |
| samples | 300 | 298 |
| duration | 300 s | 301 s |
| fps source | gamescope | gamescope |
| power basis | soc | soc |
| tu-build-id | … | … |
| complete | yes | yes |

| Metric | stable | user:gungnir | Δ | Verdict |
| --- | --- | --- | --- | --- |
| ... paste from compare.py ... |

**Summary:** <n> metric(s) better, <m> worse (<k> compared).

Caveats: <AC/battery, clocks, throttling, hangs>.
Raw: `artifacts/benchmarks/<appid>/odin3/{stable,gungnir}/last-report.json`.
```

## Raw captures

Raw reports stay under `artifacts/benchmarks/<appid>/odin3/<driver>/` (git-ignored).
Point at the path in the entry; never commit the reports.
