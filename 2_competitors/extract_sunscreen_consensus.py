"""
Extract director-grade feature consensus across cohort event logs.

Reads per-second nested event logs in data/competitor_event_logs/ and asks:
  "Across the long-running ads in this cohort, which cinematic / audio
   choices appear in MORE than 30% of seconds?"

Outputs the consensus features sorted by prevalence — these are the
choices that recur enough to look like deliberate craft rather than noise.

This is descriptive (what these ads look like), NOT comparative (vs
baseline) — true lift requires event logs for a baseline cohort, which
costs Gemini-Pro budget we haven't spent yet.

Usage:
  venv/bin/python3 2_competitors/extract_sunscreen_consensus.py
  # → data/sunscreen_consensus.json
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).parent.parent
EVENT_LOGS_DIR = ROOT / "data" / "competitor_event_logs"
ADS_PATH = ROOT / "data" / "competitor_ads.json"
OUT_PATH = ROOT / "data" / "sunscreen_consensus.json"

MIN_PREVALENCE = 0.30   # feature must appear in ≥30% of seconds
TOP_PER_FIELD = 4       # keep top 4 values per nested field

# 5 long-running sunscreen benchmarks (verified from competitor_ads.json hooks)
SUNSCREEN_COHORT = [
    "3844531592455035",   # Dot & Key — Ultra-light SPF 50+ tinted
    "1446714096566823",   # mCaffeine — Sunscreen Body Lotion
    "1171488621550805",   # Dot & Key — sakshialone tinted SPF
    "1638320003833511",   # RE'EQUIL — HA + SPF 50+ PA++
    "1184238083547018",   # Earth Rhythm — tinted sunscreen
]


# Nested fields to walk. Each path is dotted; "_" suffixes match nested dicts.
NESTED_PATHS = [
    "shot.subject", "shot.framing", "shot.angle", "shot.lens_feel",
    "shot.depth_of_field", "shot.camera_movement", "shot.background",
    "lighting.direction", "lighting.quality", "lighting.color_temp",
    "subject_detail.expression", "subject_detail.demographic",
    "subject_detail.ethnicity", "subject_detail.skin_visible",
    "product_detail.form", "product_detail.color", "product_detail.texture",
    "product_detail.handling", "product_detail.surface",
    "transitions.cut_style",
    "audio.music_event", "audio.music_energy", "audio.voice_energy",
]
# Fields that are bool — count true rate
BOOL_PATHS = ["transitions.cut_at_start", "product_detail.on_screen"]
# Fields that are comma-separated lists — split and count tokens
CSV_PATHS = ["audio.music_instruments", "audio.sfx"]


def get_nested(d: dict, path: str):
    cur = d
    for k in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(k)
    return cur


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cohort", choices=["sunscreen", "all"], default="sunscreen",
                    help="Which event logs to aggregate (default: 5 sunscreen benchmarks)")
    ap.add_argument("--out", default=str(OUT_PATH))
    args = ap.parse_args()

    if not EVENT_LOGS_DIR.exists():
        raise SystemExit(f"No event logs at {EVENT_LOGS_DIR}")

    ads_meta = {}
    if ADS_PATH.exists():
        for a in json.loads(ADS_PATH.read_text()):
            if a.get("library_id"):
                ads_meta[a["library_id"]] = a

    if args.cohort == "sunscreen":
        files = [EVENT_LOGS_DIR / f"{lid}.json" for lid in SUNSCREEN_COHORT
                 if (EVENT_LOGS_DIR / f"{lid}.json").exists()]
        print(f"Cohort: sunscreen ({len(files)}/{len(SUNSCREEN_COHORT)} files found)")
    else:
        files = sorted(EVENT_LOGS_DIR.glob("*.json"))
    if not files:
        raise SystemExit(f"No JSONs in {EVENT_LOGS_DIR}")

    cohort = []  # one entry per ad
    total_seconds = 0
    nested_counts: dict[str, Counter] = defaultdict(Counter)
    bool_counts: dict[str, int] = defaultdict(int)
    csv_counts: dict[str, Counter] = defaultdict(Counter)
    per_ad_features: dict[str, set] = defaultdict(set)  # for "appears in N/5 ads"

    for f in files:
        try:
            entries = json.loads(f.read_text())
        except Exception as e:
            print(f"  skip {f.name}: {e}")
            continue
        if not isinstance(entries, list) or not entries:
            continue
        if "_error" in (entries[0] or {}):
            print(f"  skip {f.name}: extraction error")
            continue

        ad_meta = ads_meta.get(f.stem, {})
        cohort.append({
            "library_id": f.stem,
            "brand": ad_meta.get("brand", "?"),
            "days_running": ad_meta.get("days_running"),
            "n_seconds": len(entries),
        })

        for e in entries:
            total_seconds += 1
            for path in NESTED_PATHS:
                v = get_nested(e, path)
                if v in (None, "", "n/a"):
                    continue
                v = str(v).strip()
                nested_counts[path][v] += 1
                per_ad_features[f"{path}={v}"].add(f.stem)
            for path in BOOL_PATHS:
                v = get_nested(e, path)
                if v is True:
                    bool_counts[path] += 1
                    per_ad_features[f"{path}=true"].add(f.stem)
            for path in CSV_PATHS:
                v = get_nested(e, path)
                if not v:
                    continue
                for tok in str(v).split(","):
                    tok = tok.strip().lower()
                    if tok:
                        csv_counts[path][tok] += 1
                        per_ad_features[f"{path}~{tok}"].add(f.stem)

    n_ads = len(cohort)
    print(f"\nCohort: {n_ads} ads, {total_seconds} total seconds\n")

    consensus = []
    # Nested categorical
    for path, counter in nested_counts.items():
        for value, count in counter.most_common(TOP_PER_FIELD):
            prevalence = count / total_seconds
            if prevalence < MIN_PREVALENCE:
                continue
            ads_with = len(per_ad_features.get(f"{path}={value}", set()))
            consensus.append({
                "feature": f"{path} = {value}",
                "kind": "categorical",
                "prevalence": round(prevalence, 3),
                "seconds": count,
                "appears_in_ads": f"{ads_with}/{n_ads}",
            })
    # Bool
    for path, count in bool_counts.items():
        prevalence = count / total_seconds
        if prevalence < MIN_PREVALENCE:
            continue
        ads_with = len(per_ad_features.get(f"{path}=true", set()))
        consensus.append({
            "feature": f"{path} = true",
            "kind": "boolean",
            "prevalence": round(prevalence, 3),
            "seconds": count,
            "appears_in_ads": f"{ads_with}/{n_ads}",
        })
    # CSV tokens
    for path, counter in csv_counts.items():
        for tok, count in counter.most_common(TOP_PER_FIELD):
            prevalence = count / total_seconds
            if prevalence < MIN_PREVALENCE:
                continue
            ads_with = len(per_ad_features.get(f"{path}~{tok}", set()))
            consensus.append({
                "feature": f"{path} contains '{tok}'",
                "kind": "csv-token",
                "prevalence": round(prevalence, 3),
                "seconds": count,
                "appears_in_ads": f"{ads_with}/{n_ads}",
            })

    consensus.sort(key=lambda x: -x["prevalence"])

    out = {
        "cohort": cohort,
        "n_ads": n_ads,
        "total_seconds": total_seconds,
        "min_prevalence_threshold": MIN_PREVALENCE,
        "consensus_features": consensus,
    }
    OUT_PATH.write_text(json.dumps(out, indent=2, ensure_ascii=False))
    print(f"✅ {len(consensus)} consensus features written to {OUT_PATH}\n")
    print("Top 15 by prevalence:")
    for c in consensus[:15]:
        print(f"  {c['prevalence']*100:5.1f}%  ({c['appears_in_ads']:>4})  {c['feature']}")


if __name__ == "__main__":
    main()
