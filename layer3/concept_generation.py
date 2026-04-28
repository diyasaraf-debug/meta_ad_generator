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
  venv/bin/python3 layer3/concept_generation.py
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

from gemini_client import generate

INSIGHTS_PATH = Path(__file__).parent.parent / "data" / "insights.json"
OUT_PATH = Path(__file__).parent.parent / "data" / "concepts.json"

CONCEPTS_PER_THEME = 2   # generate 2 distinct big ideas per theme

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


def generate_concepts_for_theme(theme: dict, trace_id: str | None = None) -> list[dict]:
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
    )

    with timed("layer3.generate_concepts", trace_id=trace_id,
               theme_id=theme.get("theme_id"),
               core_theme=theme.get("core_theme")) as ev:
        result = generate({
            "system": CONCEPT_SYSTEM,
            "prompt": prompt,
            "model": "gemini-3.1-pro-preview",
            "response_mime_type": "application/json",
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
    log_event("layer3", "concept_run_start", trace_id=trace_id, n_themes=len(themes))

    all_concepts = []
    for i, theme in enumerate(themes):
        print(f"  [{i+1}/{len(themes)}] {theme['core_theme']} (n={theme.get('total_units', '?')}) ...")
        concepts = generate_concepts_for_theme(theme, trace_id=trace_id)
        for c in concepts:
            print(f"    → [{c.get('concept_id', '?')}] {c.get('big_idea', '')[:80]}")
        all_concepts.extend(concepts)
        time.sleep(0.5)

    log_event("layer3", "concept_run_complete", trace_id=trace_id,
              n_concepts=len(all_concepts), n_themes=len(themes))
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(all_concepts, indent=2, ensure_ascii=False))
    print(f"\nSaved {len(all_concepts)} concepts → {OUT_PATH}")


if __name__ == "__main__":
    main()
