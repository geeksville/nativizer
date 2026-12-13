#!/usr/bin/env python3
"""Render a Markdown comparison of two nativizer measurement reports.

Usage:
    compare.py LEGACY.json NATIVE.json [--all] [--heading TEXT] [--context TEXT]

LEGACY is the FEX/Intel baseline, NATIVE the ARM64-swapped run. By default only
differences above the per-metric threshold are listed; --all prints every metric
that exists in at least one report. Designed for pasting into doc/benchmarks.md.
"""

import argparse
import json
import sys

# (json key, label, unit, number format, better, threshold percent)
METRICS = [
    ("fps", "FPS", "fps", ".1", "higher", 3.0),
    ("frametime_ms", "Frame time", "ms", ".2", "lower", 3.0),
    ("cpu_cores", "Game CPU", "cores", ".2", "lower", 5.0),
    ("cpu_pct", "Game CPU share", "%", ".1", "lower", 5.0),
    ("game_rss_mb", "Game RSS", "MB", ".0", "lower", 3.0),
    ("game_pss_mb", "Game PSS", "MB", ".0", "lower", 3.0),
    ("cpu_temp_c", "CPU temp", "\u00b0C", ".1", "lower", 2.0),
    ("cpu_freq_mhz", "CPU clock", "MHz", ".0", "neutral", 5.0),
    ("gpu_freq_mhz", "GPU clock", "MHz", ".0", "neutral", 5.0),
    ("gpu_temp_c", "GPU temp", "\u00b0C", ".1", "lower", 2.0),
    ("soc_power_w", "SoC power", "W", ".2", "lower", 5.0),
    ("battery_power_w", "Battery power", "W", ".2", "lower", 5.0),
    ("psi_cpu_some_pct", "CPU PSI", "%", ".1", "lower", 5.0),
]

DERIVED = [
    ("joules_per_frame", "Energy/frame", "J", ".3", "lower", 5.0),
    ("cpu_ms_per_frame", "CPU-ms/frame", "ms", ".2", "lower", 5.0),
    ("fps_per_watt", "FPS/W", "fps/W", ".2", "higher", 5.0),
    ("power_avg_w", "Power average", "W", ".2", "lower", 5.0),
]


def load(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as exc:
        sys.exit(f"compare: cannot read {path}: {exc}")


def metric_value(report, key):
    entry = report.get("metrics", {}).get(key)
    if not isinstance(entry, dict):
        return None
    value = entry.get("avg")
    return float(value) if isinstance(value, (int, float)) else None


def derived_value(report, key):
    value = report.get("derived", {}).get(key)
    return float(value) if isinstance(value, (int, float)) else None


def value_of(report, key, derived):
    return derived_value(report, key) if derived else metric_value(report, key)


def fmt(value, spec):
    return "\u2014" if value is None else format(value, spec + "f")


def delta_pct(native, legacy):
    if native is None or legacy is None or legacy == 0:
        return None
    return (native - legacy) / abs(legacy) * 100.0


def verdict(delta, better):
    if delta is None or better == "neutral":
        return "\u2014"
    better_native = delta > 0 if better == "higher" else delta < 0
    return "native better" if better_native else "native worse"


def source(report, name):
    value = report.get("sources", {}).get(name)
    return value if value else "\u2014"


def run_meta(report):
    window = report.get("window", {})
    duration = window.get("duration_s")
    samples = window.get("samples")
    return {
        "mode": report.get("mode", "\u2014"),
        "samples": samples if isinstance(samples, int) else "\u2014",
        "duration": f"{duration:.0f} s" if isinstance(duration, (int, float)) else "\u2014",
        "fps source": source(report, "fps") or "\u2014",
        "power basis": report.get("derived", {}).get("power_basis") or "\u2014",
        "complete": "yes" if report.get("complete") else "NO",
    }


def main():
    parser = argparse.ArgumentParser(
        description="Compare a legacy (FEX) and a native ARM64 nativizer report."
    )
    parser.add_argument("legacy", help="measurement JSON of the legacy/FEX run")
    parser.add_argument("native", help="measurement JSON of the native run")
    parser.add_argument(
        "--all", action="store_true", help="also print differences below threshold"
    )
    parser.add_argument("--heading", help="optional Markdown heading for the section")
    parser.add_argument("--context", help="optional one-line context (date, build, ...)")
    args = parser.parse_args()

    legacy = load(args.legacy)
    native = load(args.native)

    if args.heading:
        print(f"## {args.heading}\n")
    if args.context:
        print(f"{args.context}\n")

    meta_l = run_meta(legacy)
    meta_n = run_meta(native)
    print("| Run | Legacy (FEX) | Native ARM64 |")
    print("| --- | --- | --- |")
    for key in ("mode", "samples", "duration", "fps source", "power basis", "complete"):
        print(f"| {key} | {meta_l[key]} | {meta_n[key]} |")
    print()

    rows = []
    skipped = []
    for key, label, unit, spec, better, threshold in METRICS:
        rows.append((key, label, unit, spec, better, threshold, False))
    for key, label, unit, spec, better, threshold in DERIVED:
        rows.append((key, label, unit, spec, better, threshold, True))

    printed = 0
    better_count = 0
    worse_count = 0
    print("| Metric | Legacy (FEX) | Native ARM64 | \u0394 | Verdict |")
    print("| --- | --- | --- | --- | --- |")
    for key, label, unit, spec, better, threshold, derived in rows:
        native_v = value_of(native, key, derived)
        legacy_v = value_of(legacy, key, derived)
        delta = delta_pct(native_v, legacy_v)
        significant = delta is not None and abs(delta) >= threshold
        if not significant and not args.all:
            if native_v is not None or legacy_v is not None:
                skipped.append((label, delta, threshold))
            continue
        printed += 1
        delta_text = "\u2014" if delta is None else f"{delta:+.1f}%"
        note = verdict(delta, better) if significant else "\u2014"
        if significant and note == "native better":
            better_count += 1
        elif significant and note == "native worse":
            worse_count += 1
        print(
            f"| {label} | {fmt(legacy_v, spec)} {unit} | {fmt(native_v, spec)} {unit} "
            f"| {delta_text} | {note} |"
        )
    if printed == 0:
        print("| \u2014 | no metric present in both reports | \u2014 | \u2014 | \u2014 |")
    print()

    if skipped:
        labels = ", ".join(
            f"{label} ({'no delta' if delta is None else f'{delta:+.1f}%'}, "
            f"threshold {threshold:.0f}%)"
            for label, delta, threshold in skipped
        )
        print(f"Below threshold (not shown; use --all): {labels}\n")

    notes = []
    if legacy.get("mode") not in (None, "observe"):
        notes.append(f"legacy report mode is {legacy.get('mode')!r}, expected 'observe'")
    if native.get("mode") not in (None, "swap"):
        notes.append(f"native report mode is {native.get('mode')!r}, expected 'swap'")
    for name, report in (("legacy", legacy), ("native", native)):
        window = report.get("window", {})
        if not report.get("complete"):
            notes.append(f"{name} report is incomplete")
        if window.get("startup_window"):
            notes.append(f"{name} still inside the startup window")
        if window.get("samples", 0) == 0:
            notes.append(f"{name} has no samples")
        if not report.get("sources", {}).get("fps"):
            notes.append(f"{name} has no FPS source")
    for note in notes:
        print(f"> warning: {note}")
    if notes:
        print()

    fps_delta = delta_pct(metric_value(native, "fps"), metric_value(legacy, "fps"))
    energy_delta = delta_pct(
        derived_value(native, "joules_per_frame"),
        derived_value(legacy, "joules_per_frame"),
    )
    summary = (
        f"**Summary:** {better_count} metric(s) better, {worse_count} worse "
        f"({printed} compared)."
    )
    if fps_delta is not None:
        summary += f" FPS {fps_delta:+.1f}%."
    if energy_delta is not None:
        summary += f" Energy/frame {energy_delta:+.1f}%."
    print(summary)


if __name__ == "__main__":
    main()
