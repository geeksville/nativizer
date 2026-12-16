# Turnip driver benchmarks — system (`stable`) vs. Gungnir

Native Armada GPU-driver comparison, done with the same measurement harness as
`../doc/benchmarks.md` and the rules in
`../.clinerules/skills/benchmarking/SKILL.md`. One entry = one validated pair
on one device, same scene, same launch route, same duration.

**No results yet** — this file is seeded by `PLAN.md` Phase 4. Fill it in by
pasting `compare.py` output; do not hand-type numbers.

## First target: Enshrouded (appid 1203620, build 27410447)

High-FPS-demand title; runs through Proton with a **Vulkan** path
(winevulkan → Turnip). **Operator required:** from launch it takes **up to ~1 min**
to reach a representative complex scene, so **discard the first ≥60 s** of every
run (`--ignore-start 60`) and start the timed window only once the operator is set
up. Compare three drivers: **`stable` (Mesa 26.3.1)** vs **`user:armada-turnip`**
(vanilla Mesa 27.0-devel) vs **`user:gungnir`** (27 + Gungnir). Take GPU power
(`power_basis`) and FPS from the same launch route (Steam Game Mode → gamescope).

## Method (summary)

- **Axis compared:** Armada per-game `turnipDriver` = `stable` (system Mesa
  `26.3.1`) vs. `user:gungnir` (Mesa `27.0.0-devel` + Gungnir's portable hunks).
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
