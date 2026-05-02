"""
Compare TRIBE-derived 7-dim profiles between two ad sets:
  - benchmark set (e.g., 5 long-running competitor sunscreen ads)
  - candidate set (e.g., 3 of our generated sunscreen ads)

Outputs a markdown comparison report + a JSON with stats per dimension.

Reports the honest distinction:
  - "directionally better" (median delta > 0)
  - "robustly better"      (our 25th percentile > benchmark median)
  - "really better"        (non-overlapping IQRs OR Cohen's d > 0.8)
And bootstrap-95% CI on each delta.

Usage:
  venv/bin/python3 4_tribe/compare_distributions.py \
     --benchmark library_id_1,library_id_2,... \
     --candidate angle_id_1,angle_id_2,...     \
     --label "sunscreen experiment"            \
     --out data/sunscreen_comparison.md
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import List

import numpy as np

ROOT = Path(__file__).parent.parent
PROFILES_DIR = ROOT / "data" / "tribe_predictions"

DIMS = [
    ("attention_capture",   "composite"),
    ("memory_encoding",     "composite"),
    ("cognitive_fluency",   "composite"),
    ("behavioral_intent",   "composite"),
    ("contextual_fit",      "composite"),
]
EMOTION_FIELDS = [
    ("emotional_response.valence",  "valence"),
    ("emotional_response.arousal",  "arousal"),
    ("emotional_response.visceral", "visceral"),
]


def load_profile(stem: str) -> dict | None:
    p = PROFILES_DIR / stem / "profile.json"
    if not p.exists():
        print(f"[warn] missing profile: {p}", file=sys.stderr)
        return None
    return json.loads(p.read_text())


def get_value(profile: dict, dotted: str) -> float | None:
    cur = profile
    for k in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(k)
    return float(cur) if isinstance(cur, (int, float)) else None


def stats(values: List[float]) -> dict:
    if not values:
        return {"n": 0}
    sorted_v = sorted(values)
    n = len(sorted_v)
    return {
        "n":      n,
        "min":    round(sorted_v[0], 4),
        "max":    round(sorted_v[-1], 4),
        "mean":   round(statistics.mean(sorted_v), 4),
        "median": round(statistics.median(sorted_v), 4),
        "p25":    round(sorted_v[max(0, int(0.25 * (n - 1)))], 4),
        "p75":    round(sorted_v[min(n - 1, int(0.75 * (n - 1)))], 4),
        "std":    round(statistics.stdev(sorted_v), 4) if n > 1 else 0.0,
    }


def cohens_d(a: List[float], b: List[float]) -> float | None:
    """Effect size: > 0.8 is large, 0.5 medium, 0.2 small."""
    if len(a) < 2 or len(b) < 2:
        return None
    mean_a, mean_b = statistics.mean(a), statistics.mean(b)
    pooled_std = ((statistics.stdev(a) ** 2 + statistics.stdev(b) ** 2) / 2) ** 0.5
    if pooled_std == 0:
        return None
    return round((mean_a - mean_b) / pooled_std, 3)


def bootstrap_ci(a: List[float], b: List[float], iters: int = 1000) -> tuple:
    """Bootstrap-95% CI on (median(a) - median(b))."""
    if not a or not b:
        return (None, None)
    rng = np.random.default_rng(42)
    deltas = []
    for _ in range(iters):
        sa = rng.choice(a, size=len(a), replace=True)
        sb = rng.choice(b, size=len(b), replace=True)
        deltas.append(np.median(sa) - np.median(sb))
    return (round(float(np.percentile(deltas, 2.5)), 4),
            round(float(np.percentile(deltas, 97.5)), 4))


def verdict(cand_stats: dict, bench_stats: dict, d: float | None,
            ci: tuple) -> str:
    """Categorise the comparison: tie / directional / robust / really better."""
    if not cand_stats or cand_stats["n"] == 0 or bench_stats["n"] == 0:
        return "n/a"
    delta_median = cand_stats["median"] - bench_stats["median"]
    delta_lo, delta_hi = ci
    really = delta_lo is not None and delta_lo > 0 and abs(d or 0) >= 0.8
    robust = (cand_stats["p25"] > bench_stats["median"])
    direction = delta_median > 0
    if really:
        return "REALLY BETTER (large effect, CI excludes 0)"
    if robust:
        return "ROBUSTLY BETTER (our worst beats their typical)"
    if direction:
        if delta_lo is not None and delta_lo > 0:
            return f"BETTER (CI excludes 0, but small effect)"
        return f"directionally better (CI includes 0 — could be noise)"
    if delta_median == 0:
        return "tied"
    if delta_hi is not None and delta_hi < 0:
        return "WORSE (CI excludes 0)"
    return "directionally worse"


def render_markdown(label: str, bench_ids: list, cand_ids: list,
                    rows: list[dict]) -> str:
    md = []
    md.append(f"# Comparison: {label}")
    md.append(f"\nBenchmark (n={len(bench_ids)}): `{', '.join(bench_ids)}`")
    md.append(f"\nCandidate (n={len(cand_ids)}): `{', '.join(cand_ids)}`")
    md.append("\n## Per-dimension distributional comparison\n")
    md.append("| Dimension | Benchmark median (range) | Candidate median (range) | Δ median | Bootstrap 95% CI on Δ | Cohen's d | Verdict |")
    md.append("|---|---|---|---|---|---|---|")
    for r in rows:
        bm = r["benchmark"]
        cd = r["candidate"]
        bm_str = f'{bm["median"]} ({bm["min"]}–{bm["max"]})' if bm["n"] else "—"
        cd_str = f'{cd["median"]} ({cd["min"]}–{cd["max"]})' if cd["n"] else "—"
        delta = round(cd["median"] - bm["median"], 4) if (bm["n"] and cd["n"]) else "—"
        ci = f'[{r["ci_lo"]}, {r["ci_hi"]}]' if r["ci_lo"] is not None else "—"
        d = r["cohens_d"] if r["cohens_d"] is not None else "—"
        md.append(f'| {r["dimension"]} | {bm_str} | {cd_str} | {delta} | {ci} | {d} | {r["verdict"]} |')

    md.append("\n## Honest interpretation\n")
    md.append("- **directionally better**: median delta > 0 but CI includes 0 — could be sampling noise")
    md.append("- **BETTER**: CI excludes 0 (small but real effect)")
    md.append("- **ROBUSTLY BETTER**: even our 25th percentile beats their median")
    md.append("- **REALLY BETTER**: large effect (Cohen's d ≥ 0.8) AND CI excludes 0")
    md.append(f"\nWith small samples (benchmark n={len(bench_ids)}, candidate n={len(cand_ids)}), only \"BETTER\" or stronger should be claimed publicly.")
    return "\n".join(md)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--benchmark", required=True,
                    help="comma-separated stems of profile dirs in data/tribe_predictions/")
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--label", default="comparison")
    ap.add_argument("--out", default="data/comparison.md")
    args = ap.parse_args()

    bench_ids = [s.strip() for s in args.benchmark.split(",") if s.strip()]
    cand_ids  = [s.strip() for s in args.candidate.split(",") if s.strip()]

    bench_profiles = [p for p in (load_profile(s) for s in bench_ids) if p]
    cand_profiles  = [p for p in (load_profile(s) for s in cand_ids) if p]

    rows = []
    for dim_name, dim_field in DIMS:
        bench_vals = [v for v in (get_value(p, f"{dim_name}.{dim_field}") for p in bench_profiles) if v is not None]
        cand_vals  = [v for v in (get_value(p, f"{dim_name}.{dim_field}") for p in cand_profiles) if v is not None]
        bm = stats(bench_vals)
        cd = stats(cand_vals)
        d = cohens_d(cand_vals, bench_vals)
        ci_lo, ci_hi = bootstrap_ci(cand_vals, bench_vals)
        v = verdict(cd, bm, d, (ci_lo, ci_hi))
        rows.append({"dimension": dim_name, "benchmark": bm, "candidate": cd,
                     "cohens_d": d, "ci_lo": ci_lo, "ci_hi": ci_hi, "verdict": v})

    for path, label in EMOTION_FIELDS:
        bench_vals = [v for v in (get_value(p, path) for p in bench_profiles) if v is not None]
        cand_vals  = [v for v in (get_value(p, path) for p in cand_profiles) if v is not None]
        bm, cd = stats(bench_vals), stats(cand_vals)
        d = cohens_d(cand_vals, bench_vals)
        ci_lo, ci_hi = bootstrap_ci(cand_vals, bench_vals)
        rows.append({"dimension": f"emotion · {label}", "benchmark": bm, "candidate": cd,
                     "cohens_d": d, "ci_lo": ci_lo, "ci_hi": ci_hi,
                     "verdict": verdict(cd, bm, d, (ci_lo, ci_hi))})

    md = render_markdown(args.label, bench_ids, cand_ids, rows)
    Path(args.out).write_text(md)

    json_out = Path(args.out).with_suffix(".json")
    json_out.write_text(json.dumps({
        "label": args.label,
        "benchmark_ids": bench_ids,
        "candidate_ids": cand_ids,
        "rows": rows,
    }, indent=2))

    print(md)
    print(f"\n\nSaved → {args.out}")
    print(f"        {json_out}")


if __name__ == "__main__":
    main()
