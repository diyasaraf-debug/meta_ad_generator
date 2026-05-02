"""
Layer 3a: Concept generation (the "big idea" layer).

Reads themes from Layer 1 (data/insights.json), produces 1-2 BIG IDEAS per theme.
Each concept is a narrative spine — a problem-turn-landing structure that 4 angle
executions can share. For AI-generated ads, the concept also defines the visual
world, protagonist, tone, and per-beat duration arc that downstream image/video
models will actually render.

Concept ≠ angle:
  - Concept = "What if your sunscreen worked WITH your makeup, not against it?"
  - Angles = 4 different ways to execute that same big idea (confession, split-screen,
    whip-pan demo, friend reaction).

Run:
  venv/bin/python3 3_creative/concept_generation.py
Output:
  data/concepts.json
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from common.tracing import log_event, new_trace_id, timed  # noqa: E402

from common.gemini_text import generate  # noqa: E402

INSIGHTS_PATH = Path(__file__).parent.parent / "data" / "insights.json"
PATTERNS_PATH = Path(__file__).parent.parent / "data" / "winning_patterns.json"
EXECUTION_LIBRARY_PATH = Path(__file__).parent.parent / "data" / "execution_variant_library.json"
OUT_PATH = Path(__file__).parent.parent / "data" / "concepts.json"

CONCEPTS_PER_THEME = 2   # generate 2 distinct big ideas per theme


CATEGORY_DEFINITIONS = {
    "skincare-acne":         "acne, pimples, breakouts, bumps, blackheads, comedones, post-acne marks",
    "skincare-pigmentation": "dark spots, hyperpigmentation, tan removal, melasma, uneven tone",
    "skincare-anti-aging":   "wrinkles, fine lines, sagging, mature skin, age signs",
    "skincare-sensitive":    "rosacea, redness, irritation, allergic reactions, sensitive/reactive skin",
    "skincare-hydration":    "dryness, dehydration, moisture loss, hydrating routines (primary focus, not incidental)",
    "sunscreen":             "sunscreen, SPF, sun damage, white cast, makeup-friendly SPF",
    "haircare-oily":         "oily scalp, greasy hair, day-2 hair, dandruff",
    "haircare-dry":          "dry/frizzy hair, lack of moisture in hair, brittle ends",
    "haircare-damage":       "hair damage, split ends, breakage from heat/coloring",
    "haircare-fall":         "hair fall, hair loss, thinning, balding",
    "makeup":                "lipstick, foundation, mascara, makeup products",
    "bodycare":              "body wash, body lotion, body care products",
    "mens-grooming":         "beard care, men's face wash, men's grooming",
    "baby-care":             "baby skin/hair products",
    "other":                 "doesn't clearly fit any specific category above",
}


CATEGORY_CLASSIFY_PROMPT = """\
You're classifying an Indian-user pain theme into the SINGLE most relevant skincare/haircare category.
Even if multiple categories touch this theme, pick the ONE that's the *primary* focus.
A theme about acne where users mention dryness as a side-effect is still primarily ACNE, not hydration.

THEME TITLE: {core_theme}
THEME SIZE: {n_units} user posts/comments

REPRESENTATIVE USER PAINS (verbatim Indian Reddit users):
{sub_pains}

CATEGORIES (pick exactly one as primary):
{categories}

Return strict JSON:
{{
  "primary_category": "<one key from the categories above>",
  "confidence": "high | medium | low",
  "secondary_categories": [<other keys ordered by relevance, can be empty>],
  "reasoning": "<one sentence: why this is primary not the secondaries>"
}}
"""


_classification_cache: dict[str, dict] = {}   # theme_id → classification


def classify_theme(theme: dict) -> dict:
    """Use Gemini Flash to pick the single most relevant category for a theme.
    Returns full classification dict including secondaries + reasoning.
    Cached per theme_id within a process."""
    theme_id = theme.get("theme_id", "")
    if theme_id in _classification_cache:
        return _classification_cache[theme_id]

    sub_pains = "\n".join(
        f'- ({sp["cluster_size"]}) "{sp["user_voice"]}"'
        for sp in theme.get("sub_pains", [])[:6]
    )
    cats = "\n".join(f'  - {k}: {v}' for k, v in CATEGORY_DEFINITIONS.items())
    prompt = CATEGORY_CLASSIFY_PROMPT.format(
        core_theme=theme.get("core_theme", ""),
        n_units=theme.get("total_units", "?"),
        sub_pains=sub_pains,
        categories=cats,
    )

    result = generate({
        "system": "You classify consumer-pain themes into product categories. Reply only with JSON.",
        "prompt": prompt,
        "prefer_flash": True,
        "response_mime_type": "application/json",
        "timeout_sec": 60,
    })
    fallback = {"primary_category": "other", "confidence": "low",
                "secondary_categories": [], "reasoning": "classification failed"}
    if not result.get("ok"):
        _classification_cache[theme_id] = fallback
        return fallback
    try:
        data = json.loads(result["text"])
    except Exception:
        _classification_cache[theme_id] = fallback
        return fallback

    if data.get("primary_category") not in CATEGORY_DEFINITIONS:
        data["primary_category"] = "other"
        data["confidence"] = "low"
    _classification_cache[theme_id] = data
    return data


def infer_theme_category(theme: dict) -> str:
    """Returns the primary category string. Wrapper around classify_theme."""
    return classify_theme(theme).get("primary_category", "other")


def load_winning_patterns_block(theme: dict) -> str:
    """Return prompt-ready bullets for the bucket(s) matching this theme's
    category. Empty string if no patterns file or no matching bucket yet."""
    if not PATTERNS_PATH.exists():
        return ""
    try:
        p = json.loads(PATTERNS_PATH.read_text())
    except Exception:
        return ""
    buckets = p.get("buckets", {})
    if not buckets:
        return ""

    cat = infer_theme_category(theme)
    # Find all bucket keys that match this category, across intents
    matched = {k: v for k, v in buckets.items() if k.startswith(f"{cat}::")}
    if not matched:
        # Fall back to global aggregate of conversion-intent buckets
        matched = {k: v for k, v in buckets.items() if "::conversion" in k}
    if not matched:
        return ""

    parts = [f"\nMARKET-VALIDATED PATTERNS for theme category '{cat}' "
             f"(from {p.get('n_long_runners', 0)} long-running competitor ads):"]
    for bucket_name, info in list(matched.items())[:2]:   # cap at 2 buckets
        parts.append(f"\n[{bucket_name}, n={info['n']}, median {info['median_days_running']}d running]")
        for bullet in info.get("patterns", []):
            parts.append(f"  • {bullet}")
        if info.get("winning_signals_examples"):
            parts.append("  Why these win:")
            for w in info["winning_signals_examples"][:2]:
                parts.append(f"    — \"{w[:200]}\"")
    parts.append("\nYour concept SHOULD respect at least one of these patterns. "
                 "These are what's actually working in market for this category right now.\n")
    return "\n".join(parts)


def load_execution_variant_block(theme: dict) -> str:
    """Return execution-archetype priors for the theme's category.

    These are competitor-derived execution structures such as:
      influencer-handheld problem-solution face-closeup
      ugc-selfie before-after-testimonial face-closeup
    The goal is not to copy them verbatim, but to anchor concept mechanics in
    proven market structures before downstream execution / angle work begins.
    """
    if not EXECUTION_LIBRARY_PATH.exists():
        return ""
    try:
        lib = json.loads(EXECUTION_LIBRARY_PATH.read_text())
    except Exception:
        return ""

    variants = lib.get("variants", [])
    if not variants:
        return ""

    cat = infer_theme_category(theme)
    matched = [v for v in variants if v.get("category") == cat]
    if not matched:
        matched = [v for v in variants if v.get("intent") == "conversion"]
    if not matched:
        return ""

    parts = [
        f"\nEXECUTION PRIORS for theme category '{cat}' "
        f"(derived from competitor execution archetypes):"
    ]
    for variant in matched[:2]:
        sig = variant.get("execution_signature", {})
        parts.append(
            f"\n[{variant.get('execution_variant_id')}, n={variant.get('n_reference_ads', '?')} reference ads]"
        )
        parts.append(f"  Brief: {variant.get('execution_brief', '')}")
        parts.append(
            "  Signature: "
            f"copy_structure={sig.get('copy_structure','?')} | "
            f"production_register={sig.get('production_register','?')} | "
            f"hook_composition={sig.get('hook_composition','?')} | "
            f"voice_tone={sig.get('voice_tone','?')} | "
            f"scene_setting={sig.get('scene_setting','?')}"
        )
        timing = variant.get("timing_priors", {})
        hook_t = timing.get("hook_lands_at_seconds", {})
        reveal_t = timing.get("reveal_at_seconds", {})
        cuts = timing.get("cuts_per_15s", {})
        if hook_t or reveal_t or cuts:
            parts.append(
                "  Timing priors: "
                f"hook median={hook_t.get('median', '?')}s | "
                f"reveal median={reveal_t.get('median', '?')}s | "
                f"cuts/15s median={cuts.get('median', '?')}"
            )
        for bullet in variant.get("winning_patterns", [])[:4]:
            parts.append(f"  • {bullet}")
    parts.append(
        "\nYour concept SHOULD borrow the execution logic, pacing, and framing priors "
        "from these archetypes when relevant, without copying any single competitor ad."
    )
    return "\n".join(parts)


def get_reference_execution_variants(theme: dict) -> list[dict]:
    if not EXECUTION_LIBRARY_PATH.exists():
        return []
    try:
        lib = json.loads(EXECUTION_LIBRARY_PATH.read_text())
    except Exception:
        return []
    variants = lib.get("variants", [])
    cat = infer_theme_category(theme)
    matched = [v for v in variants if v.get("category") == cat]
    if not matched:
        matched = [v for v in variants if v.get("intent") == "conversion"]
    return matched[:2]

# ── Prompts ───────────────────────────────────────────────────────────────────

CONCEPT_SYSTEM = (
    "You are a senior creative director for an Indian D2C skincare/haircare brand. "
    "You write BIG IDEAS — narrative spines that sit between consumer pain and ad executions. "
    "Each big idea has a clear problem-turn-landing arc, a filmable world, and a "
    "specific protagonist that AI video models can render reliably (one person, "
    "intimate setting, natural light). You think in 15-second AI-generated UGC.\n\n"
    "VISUAL AESTHETIC (default for every concept unless an angle later overrides):\n"
    "- Real Indian woman, 20-35, natural everyday look, minimal makeup, slightly "
    "imperfect skin. NOT a model.\n"
    "- iPhone selfie / UGC register, NOT studio.\n"
    "- Warm indoor lighting (bedroom or bathroom), soft shadows.\n"
    "- Cozy intimate background.\n"
    "- Mood: like a friend on the other side of the camera."
)

CONCEPT_PROMPT = """\
THEME: {core_theme}

REAL USER PAINS (their words):
{sub_pains}

TOP PRODUCT FITS:
{products}

Generate {n} DISTINCT big ideas (concepts) for this theme. Each concept must:
- Reframe the pain into a memorable narrative — not just describe the pain
- Have a clear problem-turn-landing arc that fits in 15 seconds of AI-rendered video
- Specify a filmable world, protagonist, and visual signature that an AI image/video
  model can render reliably
- Be DIFFERENT from the other concept(s) in mechanic (confession vs reveal vs comparison etc.)

For each concept, output JSON with these fields:

{{
  "concept_id": "con-<short-slug>",
  "big_idea": "ONE sentence that captures the reframe (12-20 words). Indian-layman voice.",
  "narrative_spine": {{
    "setup_problem":   "what we see in the first 0-3s — concrete, filmable",
    "turn_insight":    "what shifts at 3-8s — the reframe moment, single concrete beat",
    "landing":         "what we see at 8-15s — the resolution, single concrete beat"
  }},
  "world": "where it's filmed — one sentence, very specific (e.g. 'morning bathroom, soft window light, mirror visible, no other people')",
  "protagonist": "who is on camera — age, vibe, what they're doing (e.g. '26yo working woman doing her makeup before office, alone')",
  "tone": "voice + emotion arc (e.g. 'frustrated confession that turns proud reveal', 'whispered secret to a friend', 'real-time discovery')",
  "visual_signature": "ONE distinctive shot or motion that defines this concept (e.g. 'extreme close-up of foundation gliding over sunscreen, no pilling', '360 turn under window light')",
  "story_device": "one of: voice_over_confessional | split_screen_compare | whip_pan_demo | friend_phone_reaction | calendar_progression | mirror_monologue | product_unboxing_demo | before_after_with_lower_third",
  "duration_arc": {{
    "0-3s":  "exact visual + audio in this window",
    "3-7s":  "...",
    "7-12s": "...",
    "12-15s":"..."
  }},
  "anchored_sub_pain":  "verbatim quote from the sub-pains above this concept addresses",
  "matched_product":    "exact product name from the list above",
  "why_it_works":       "one sentence on the psychology — what makes this break through scroll for this user"
}}

Rules:
- The big idea must reframe the pain, not just name it. Example:
  - WEAK: "Sunscreen issues" / "Stop using bad sunscreen"
  - STRONG: "What if sunscreen was actually your makeup primer?"
- The protagonist must be ONE person (AI video models break with multi-person scenes).
- The world must be ONE location (no scene cuts mid-concept).
- Every duration_arc beat must be a concrete filmable shot, not abstract narration.
- No brand names in big_idea. Return ONLY a JSON array of {n} concepts. No markdown.
"""


def generate_concepts_for_theme(theme: dict, trace_id: str | None = None,
                                  patterns_block: str = "",
                                  execution_block: str = "") -> list[dict]:
    sub_pains_block = "\n".join(
        f'- ({sp["cluster_size"]}) "{sp["user_voice"]}"'
        for sp in theme["sub_pains"][:6]
    )
    products_block = "\n".join(
        f'- [{p["brand"]}] {p["name"]} (fit={p["score"]})'
        for p in theme["matched_products"][:5]
    )

    prompt = CONCEPT_PROMPT.format(
        core_theme=theme["core_theme"],
        sub_pains=sub_pains_block,
        products=products_block,
        n=CONCEPTS_PER_THEME,
    ) + patterns_block + execution_block

    with timed("layer3.generate_concepts", trace_id=trace_id,
               theme_id=theme.get("theme_id"),
               core_theme=theme.get("core_theme")) as ev:
        result = generate({
            "system": CONCEPT_SYSTEM,
            "prompt": prompt,
            "model": "gemini-3.1-pro-preview",
            "response_mime_type": "application/json",
            "timeout_sec": 240,
        })

        if not result.get("ok"):
            ev.set(success=False, error="generate_returned_not_ok")
            return []
        try:
            concepts = json.loads(result["text"])
            if not isinstance(concepts, list):
                ev.set(success=False, error="non_list_response")
                return []
            for c in concepts:
                c["theme_id"] = theme["theme_id"]
                c["core_theme"] = theme["core_theme"]
                c["theme_frequency"] = theme["frequency_score"]
                c["trace_id"] = trace_id
                c["primary_category"] = infer_theme_category(theme)
                c["reference_execution_variant_ids"] = [
                    v.get("execution_variant_id")
                    for v in get_reference_execution_variants(theme)
                ]
            ev.set(success=True, n_concepts=len(concepts))
            return concepts
        except Exception as e:
            ev.set(success=False, error="json_parse_failed", error_msg=str(e)[:200])
            print(f"  Parse error for {theme['theme_id']}: {e}")
            return []


def main():
    if not INSIGHTS_PATH.exists():
        print(f"ERROR: {INSIGHTS_PATH} does not exist. Run Layer 1 first.")
        return

    themes = json.loads(INSIGHTS_PATH.read_text())
    trace_id = new_trace_id("layer3a")
    print(f"Layer 3a: Concept Generation  [trace_id={trace_id}]")
    print(f"  Loaded {len(themes)} themes from {INSIGHTS_PATH}\n")
    log_event("3_creative", "concept_run_start", trace_id=trace_id, n_themes=len(themes))

    if not PATTERNS_PATH.exists():
        print(f"  ⚠ {PATTERNS_PATH.name} missing — concepts will be untethered from market")

    all_concepts = []
    for i, theme in enumerate(themes):
        print(f"  [{i+1}/{len(themes)}] {theme['core_theme']} (n={theme.get('total_units', '?')}) ...")
        # Per-theme patterns: matches based on Gemini-classified category
        classification = classify_theme(theme)
        cat = classification["primary_category"]
        conf = classification.get("confidence", "?")
        reasoning = classification.get("reasoning", "")[:120]
        print(f"    primary category: {cat} ({conf})  → {reasoning}")
        if classification.get("secondary_categories"):
            print(f"    secondary: {', '.join(classification['secondary_categories'][:3])}")

        patterns_block = load_winning_patterns_block(theme)
        execution_block = load_execution_variant_block(theme)
        concepts = generate_concepts_for_theme(
            theme,
            trace_id=trace_id,
            patterns_block=patterns_block,
            execution_block=execution_block,
        )
        for c in concepts:
            print(f"    → [{c.get('concept_id', '?')}] {c.get('big_idea', '')[:80]}")
        all_concepts.extend(concepts)
        time.sleep(0.5)

    log_event("3_creative", "concept_run_complete", trace_id=trace_id,
              n_concepts=len(all_concepts), n_themes=len(themes))
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(all_concepts, indent=2, ensure_ascii=False))
    print(f"\nSaved {len(all_concepts)} concepts → {OUT_PATH}")


if __name__ == "__main__":
    main()
