"""
Distill "winning archetypes" from long-running competitor ads,
bucketed by (category × intent) so patterns stay specific.

Replaces the global-pool approach: a long-runner sunscreen ad teaches
us about sunscreen ads, not acne. A long-runner promo teaches different
cues than a long-runner brand-anthem.

Output: data/winning_patterns.json
  {
    "n_long_runners": int,
    "buckets": {
      "skincare-acne::conversion": {
        "n": 18,
        "median_days_running": 47,
        "patterns": [
          "78% have female 25-30 protagonist",
          "67% bathroom or bedroom setting",
          "56% 4-cut structure with reveal at 0:08",
          ...
        ],
        "winning_signals": [<top 3 examples of "winning_signals" descriptions>]
      },
      "sunscreen::awareness": { ... }
    },
    "global_summary": [<aggregate observations>]
  }

Layer 3 concept generation reads from this and injects category-specific
patterns into the prompt for each theme.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).parent.parent
ANALYSIS_PATH = ROOT / "data" / "competitor_creative_analysis.json"
OUT_PATH = ROOT / "data" / "winning_patterns.json"


def get_nested(d: dict, path: str, default=None):
    cur = d
    for p in path.split("."):
        if not isinstance(cur, dict):
            return default
        cur = cur.get(p)
        if cur is None:
            return default
    return cur


def feature_distribution(ads: list[dict], path: str) -> tuple[str, float, list]:
    values = [str(get_nested(a.get("creative_analysis", {}), path, "")).strip()
              for a in ads]
    values = [v for v in values if v and v != "unknown" and v != "none"]
    if not values:
        return ("", 0.0, [])
    c = Counter(values)
    top_val, n = c.most_common(1)[0]
    top_3 = [(v, round(k / len(values), 3)) for v, k in c.most_common(3)]
    return (top_val, round(n / len(values), 3), top_3)


FEATURE_PATHS = [
    ("protagonist demographic",   "protagonist.demographic"),
    ("protagonist tone",          "protagonist.tone"),
    ("ethnicity signal",          "protagonist.ethnicity_signal"),
    ("scene primary setting",     "scene.primary_setting"),
    ("scene lighting",            "scene.lighting"),
    ("color palette",             "scene.color_palette"),
    ("hook composition",          "hook.composition"),
    ("voice gender",              "voice.gender"),
    ("voice accent",              "voice.accent"),
    ("voice energy",              "voice.energy"),
    ("voice tone",                "voice.tone"),
    ("music genre",               "music.genre"),
    ("music energy",              "music.energy"),
    ("cut style",                 "cuts.style"),
    ("copy structure",            "copy_structure"),
    ("text overlay style",        "text_overlays.style"),
    ("production register",       "production_register"),
]


def category_specific_lift(category_ads: list[dict], all_ads: list[dict],
                            min_prevalence: float = 0.30,
                            min_lift: float = 1.5) -> list[str]:
    """For each feature value, compute LIFT vs the global baseline.
    Surface only features that are BOTH:
      (1) common in this category (>= min_prevalence) AND
      (2) DISTINCTIVELY more common than the baseline (lift >= min_lift)

    Suppresses tautologies ('mens-grooming uses male voice' has lift ~4 but
    is obvious — we filter on whether the lift is INTERESTING beyond category)."""
    bullets = []
    for label, path in FEATURE_PATHS:
        # Per-feature value distribution in this category vs global
        cat_values = [str(get_nested(a.get("creative_analysis", {}), path, "")).strip()
                      for a in category_ads]
        cat_values = [v for v in cat_values if v and v not in ("unknown", "none")]
        if not cat_values:
            continue
        global_values = [str(get_nested(a.get("creative_analysis", {}), path, "")).strip()
                         for a in all_ads]
        global_values = [v for v in global_values if v and v not in ("unknown", "none")]
        if not global_values:
            continue

        cat_counter = Counter(cat_values)
        global_counter = Counter(global_values)
        n_cat, n_global = len(cat_values), len(global_values)

        for value, cat_n in cat_counter.most_common(3):
            cat_pct = cat_n / n_cat
            if cat_pct < min_prevalence:
                continue
            global_pct = global_counter.get(value, 0) / n_global
            if global_pct == 0:
                lift = float('inf')
            else:
                lift = cat_pct / global_pct
            if lift < min_lift:
                continue
            # Distinctive: this category uses {value} {lift}× more than baseline
            note = f"{int(cat_pct*100)}%"
            if global_pct > 0:
                note += f" (vs {int(global_pct*100)}% baseline → {lift:.1f}× lift)"
            else:
                note += " (unique to this category)"
            bullets.append(f"{note} — {label}: {value}")
    return bullets


def patterns_for_bucket(ads: list[dict], all_ads: list[dict]) -> list[str]:
    """Surface DISTINCTIVE features (lift-scored against the global pool)."""
    bullets = category_specific_lift(ads, all_ads)

    # Bool features (lands_within_1.5s, asmr_quality, sfx_present, etc.)
    for label, path in [("hook lands within 1.5s", "hook.lands_within_1.5s"),
                        ("ASMR quality audio", "sound_design.asmr_quality"),
                        ("SFX present", "sound_design.sfx_present")]:
        bools = [get_nested(a.get("creative_analysis", {}), path) for a in ads]
        true_count = sum(1 for b in bools if b is True)
        total = sum(1 for b in bools if isinstance(b, bool))
        if total >= 5:
            frac = true_count / total
            if frac >= 0.50:
                bullets.append(f"{int(frac*100)}% — {label}")

    # Numeric: cuts_per_15s, hook_lands_at_seconds
    cuts = [get_nested(a.get("creative_analysis", {}), "cuts.cuts_per_15s") for a in ads]
    cuts = [c for c in cuts if isinstance(c, (int, float))]
    if cuts:
        cuts.sort()
        bullets.append(f"cuts/15s — median {cuts[len(cuts)//2]:.1f} (range {cuts[0]:.1f}–{cuts[-1]:.1f})")

    hook_at = [get_nested(a.get("creative_analysis", {}), "script_timing.hook_lands_at_seconds") for a in ads]
    hook_at = [h for h in hook_at if isinstance(h, (int, float))]
    if hook_at:
        hook_at.sort()
        bullets.append(f"hook lands at — median {hook_at[len(hook_at)//2]:.1f}s (range {hook_at[0]:.1f}–{hook_at[-1]:.1f}s)")

    return bullets


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-days", type=int, default=30)
    ap.add_argument("--min-bucket-size", type=int, default=4,
                    help="don't emit patterns for buckets smaller than this")
    args = ap.parse_args()

    if not ANALYSIS_PATH.exists():
        sys.exit(f"{ANALYSIS_PATH} missing — run analyze_creative.py first")

    all_ads = json.loads(ANALYSIS_PATH.read_text())
    long_runners = [
        a for a in all_ads
        if (a.get("days_running") or 0) >= args.min_days
        and "_error" not in a.get("creative_analysis", {})
    ]

    # Bucket by (category × intent)
    buckets: dict[str, list] = defaultdict(list)
    for a in long_runners:
        ca = a.get("creative_analysis", {})
        cat = ca.get("category", "other")
        intent = ca.get("intent", "unknown")
        buckets[f"{cat}::{intent}"].append(a)

    out_buckets = {}
    for key, ads in sorted(buckets.items(), key=lambda kv: -len(kv[1])):
        if len(ads) < args.min_bucket_size:
            continue
        days_running = sorted([a.get("days_running") or 0 for a in ads])
        winning_signals = [
            get_nested(a.get("creative_analysis", {}), "winning_signals")
            for a in ads
        ]
        winning_signals = [s for s in winning_signals if isinstance(s, str) and len(s) > 20][:3]
        out_buckets[key] = {
            "n": len(ads),
            "median_days_running": days_running[len(days_running) // 2],
            "max_days_running": days_running[-1],
            "patterns": patterns_for_bucket(ads, long_runners),
            "winning_signals_examples": winning_signals,
        }

    summary = {
        "n_total_analyzed": len(all_ads),
        "n_long_runners": len(long_runners),
        "min_days": args.min_days,
        "buckets": out_buckets,
    }
    OUT_PATH.write_text(json.dumps(summary, indent=2, ensure_ascii=False))

    print(f"\nLong-runners: {len(long_runners)} (≥ {args.min_days}d)")
    print(f"Surviving buckets (≥ {args.min_bucket_size} ads each): {len(out_buckets)}")
    print()
    for key, info in out_buckets.items():
        print(f"━━━ {key}  ({info['n']} ads, median {info['median_days_running']}d running)")
        for bullet in info["patterns"]:
            print(f"   • {bullet}")
        print()
    print(f"Saved → {OUT_PATH}")


if __name__ == "__main__":
    main()
