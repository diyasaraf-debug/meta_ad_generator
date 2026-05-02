"""
Build a competitor-derived execution variant library.

This converts competitor creative analysis + winning pattern summaries into
structured execution archetypes that downstream generation can reference.

Execution variant != visual angle.
An execution variant is a reusable ad structure / mechanic such as:
  - influencer-handheld problem-solution face-closeup
  - confessional UGC before/after testimonial
  - studio-polished curiosity-question demo-action

Output:
  data/execution_variant_library.json
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).parent.parent
ANALYSIS_PATH = ROOT / "data" / "competitor_creative_analysis.json"
PATTERNS_PATH = ROOT / "data" / "winning_patterns.json"
OUT_PATH = ROOT / "data" / "execution_variant_library.json"


def load_json(path: Path):
    return json.loads(path.read_text())


def get_nested(d: dict, path: str, default=None):
    cur = d
    for p in path.split("."):
        if not isinstance(cur, dict):
            return default
        cur = cur.get(p)
        if cur is None:
            return default
    return cur


def slugify(s: str) -> str:
    s = s.lower().strip()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-") or "unknown"


def top_value(rows: list[dict], path: str, ignore: set[str] | None = None) -> str:
    ignore = ignore or set()
    c = Counter()
    for row in rows:
        value = get_nested(row.get("creative_analysis", {}), path)
        if value is None:
            continue
        value = str(value).strip()
        if not value or value in {"unknown", "none"} or value in ignore:
            continue
        c[value] += 1
    return c.most_common(1)[0][0] if c else "unknown"


def numeric_summary(rows: list[dict], path: str) -> dict:
    vals = []
    for row in rows:
        value = get_nested(row.get("creative_analysis", {}), path)
        if isinstance(value, (int, float)):
            vals.append(float(value))
    if not vals:
        return {}
    vals.sort()
    mid = vals[len(vals) // 2]
    return {
        "median": round(mid, 2),
        "min": round(vals[0], 2),
        "max": round(vals[-1], 2),
    }


def extract_examples(rows: list[dict], limit: int = 3) -> list[dict]:
    out = []
    for row in rows[:limit]:
        ca = row.get("creative_analysis", {})
        out.append({
            "library_id": row.get("library_id"),
            "brand": row.get("brand"),
            "days_running": row.get("days_running"),
            "hook": row.get("hook"),
            "winning_signals": ca.get("winning_signals"),
            "first_3s_description": get_nested(ca, "hook.first_3s_description"),
        })
    return out


def build_bucket_variant(bucket: str, rows: list[dict], patterns: dict | None) -> dict:
    category, intent = bucket.split("::", 1)
    copy_structure = top_value(rows, "copy_structure")
    production_register = top_value(rows, "production_register")
    hook_composition = top_value(rows, "hook.composition")
    voice_tone = top_value(rows, "voice.tone")
    voice_accent = top_value(rows, "voice.accent")
    protagonist_tone = top_value(rows, "protagonist.tone")
    scene_setting = top_value(rows, "scene.primary_setting")
    scene_lighting = top_value(rows, "scene.lighting")
    music_energy = top_value(rows, "music.energy")
    cut_style = top_value(rows, "cuts.style")

    archetype_bits = [
        category,
        intent,
        production_register,
        copy_structure,
        hook_composition,
    ]
    archetype_id = "exec-" + "-".join(slugify(part) for part in archetype_bits if part and part != "unknown")

    script_timing = {
        "hook_lands_at_seconds": numeric_summary(rows, "script_timing.hook_lands_at_seconds"),
        "reveal_at_seconds": numeric_summary(rows, "script_timing.reveal_or_solution_at_seconds"),
        "cta_at_seconds": numeric_summary(rows, "script_timing.cta_at_seconds"),
        "cuts_per_15s": numeric_summary(rows, "cuts.cuts_per_15s"),
    }

    execution_brief = (
        f"For {category} {intent} ads, the dominant execution pattern is "
        f"{production_register} with a {copy_structure} structure and a "
        f"{hook_composition} opening. Voice tends to be {voice_tone} in "
        f"{voice_accent}, with {scene_lighting} lighting and {cut_style} cuts."
    )

    return {
        "execution_variant_id": archetype_id,
        "category": category,
        "intent": intent,
        "n_reference_ads": len(rows),
        "execution_signature": {
            "copy_structure": copy_structure,
            "production_register": production_register,
            "hook_composition": hook_composition,
            "voice_tone": voice_tone,
            "voice_accent": voice_accent,
            "protagonist_tone": protagonist_tone,
            "scene_setting": scene_setting,
            "scene_lighting": scene_lighting,
            "music_energy": music_energy,
            "cut_style": cut_style,
        },
        "timing_priors": script_timing,
        "winning_patterns": (patterns or {}).get("patterns", []),
        "winning_signals_examples": (patterns or {}).get("winning_signals_examples", []),
        "reference_ads": extract_examples(rows),
        "execution_brief": execution_brief,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT_PATH))
    ap.add_argument("--min-bucket-size", type=int, default=3)
    args = ap.parse_args()

    if not ANALYSIS_PATH.exists():
        raise SystemExit(f"Missing {ANALYSIS_PATH}")

    rows = load_json(ANALYSIS_PATH)
    patterns = load_json(PATTERNS_PATH) if PATTERNS_PATH.exists() else {"buckets": {}}
    patterns_by_bucket = patterns.get("buckets", {})

    by_bucket: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        ca = row.get("creative_analysis", {})
        if "_error" in ca:
            continue
        category = ca.get("category", "other")
        intent = ca.get("intent", "unknown")
        by_bucket[f"{category}::{intent}"].append(row)

    variants = []
    for bucket, bucket_rows in sorted(by_bucket.items(), key=lambda kv: -len(kv[1])):
        if len(bucket_rows) < args.min_bucket_size:
            continue
        variants.append(
            build_bucket_variant(
                bucket=bucket,
                rows=bucket_rows,
                patterns=patterns_by_bucket.get(bucket),
            )
        )

    out = {
        "source": "competitor creative analysis + winning patterns",
        "n_total_analyzed": len(rows),
        "n_execution_variants": len(variants),
        "variants": variants,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False))

    print(f"Saved execution variant library -> {out_path}")
    for variant in variants[:10]:
        sig = variant["execution_signature"]
        print(
            f"\n[{variant['execution_variant_id']}] "
            f"{variant['category']}::{variant['intent']}  n={variant['n_reference_ads']}"
        )
        print(
            f"  {sig['production_register']} | {sig['copy_structure']} | "
            f"{sig['hook_composition']} | {sig['voice_tone']}"
        )


if __name__ == "__main__":
    main()
