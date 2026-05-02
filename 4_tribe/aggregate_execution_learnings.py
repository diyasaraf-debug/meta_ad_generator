"""
Aggregate per-ad attribution outputs into category-level execution learnings.

Reads:
  data/attribution/<stem>/event_attribution.json
  data/competitor_creative_analysis.json

Outputs:
  data/execution_learnings.json

The goal is to derive competitor-backed execution patterns such as:
  - in sunscreen conversion ads, attention is often associated with
    face close-ups + bold overlays + conversational voice
  - memory is often associated with product-on-skin texture shots

This is still associative, not causal, but it is much more actionable than
single-ad observations.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).parent.parent
ATTR_DIR = ROOT / "data" / "attribution"
ANALYSIS_PATH = ROOT / "data" / "competitor_creative_analysis.json"
OUT_PATH = ROOT / "data" / "execution_learnings.json"


def load_json(path: Path):
    return json.loads(path.read_text())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT_PATH))
    ap.add_argument("--min-ads", type=int, default=2)
    ap.add_argument("--top-features", type=int, default=12)
    args = ap.parse_args()

    if not ANALYSIS_PATH.exists():
        raise SystemExit(f"Missing {ANALYSIS_PATH}")

    analysis_rows = load_json(ANALYSIS_PATH)
    meta_by_stem = {
        row.get("library_id"): row for row in analysis_rows if row.get("library_id")
    }

    attr_paths = sorted(ATTR_DIR.glob("*/event_attribution.json"))
    if not attr_paths:
        raise SystemExit(f"No attribution files found under {ATTR_DIR}")

    bucket_rows: dict[str, list[dict]] = defaultdict(list)
    skipped = []

    for path in attr_paths:
        stem = path.parent.name
        meta = meta_by_stem.get(stem)
        if not meta:
            skipped.append(stem)
            continue
        creative = meta.get("creative_analysis", {})
        if "_error" in creative:
            skipped.append(stem)
            continue
        category = creative.get("category", "other")
        intent = creative.get("intent", "unknown")
        bucket_rows[f"{category}::{intent}"].append({
            "stem": stem,
            "meta": meta,
            "attr": load_json(path),
        })

    out = {
        "source": "competitor attribution aggregates",
        "n_attribution_files": len(attr_paths),
        "n_buckets": 0,
        "buckets": {},
        "skipped_stems": skipped,
    }

    for bucket, rows in sorted(bucket_rows.items(), key=lambda kv: -len(kv[1])):
        if len(rows) < args.min_ads:
            continue
        dimension_counters: dict[str, Counter] = defaultdict(Counter)
        moment_examples: dict[str, list[dict]] = defaultdict(list)

        for row in rows:
            attr = row["attr"]
            for dim in attr.get("dimension_summaries", []):
                dim_name = dim.get("dimension")
                for feat in dim.get("enriched_features", []):
                    feature_key = feat.get("feature")
                    if feature_key:
                        dimension_counters[dim_name][feature_key] += 1
                for moment in dim.get("top_moments", [])[:2]:
                    if len(moment_examples[dim_name]) < 8:
                        moment_examples[dim_name].append({
                            "stem": row["stem"],
                            "t": moment.get("t"),
                            "score": moment.get("score"),
                            "voiceover_words": moment.get("voiceover_words"),
                            "text_overlay": moment.get("text_overlay"),
                            "shot": moment.get("shot"),
                            "audio": moment.get("audio"),
                        })

        bucket_out = {
            "n_ads": len(rows),
            "ads": [r["stem"] for r in rows],
            "dimensions": {},
        }
        for dim_name, counter in dimension_counters.items():
            bucket_out["dimensions"][dim_name] = {
                "top_features": [
                    {"feature": feat, "ads_count": count}
                    for feat, count in counter.most_common(args.top_features)
                ],
                "example_moments": moment_examples.get(dim_name, [])[:6],
            }
        out["buckets"][bucket] = bucket_out

    out["n_buckets"] = len(out["buckets"])

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False))

    print(f"Saved execution learnings -> {out_path}")
    print(f"Buckets: {out['n_buckets']}")
    for bucket, info in list(out["buckets"].items())[:10]:
        print(f"\n[{bucket}] n={info['n_ads']}")
        for dim_name, dim in list(info["dimensions"].items())[:3]:
            print(f"  {dim_name}:")
            for feat in dim["top_features"][:5]:
                print(f"    - {feat['feature']}  ({feat['ads_count']} ads)")


if __name__ == "__main__":
    main()
