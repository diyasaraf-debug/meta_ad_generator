"""
Layer 3b: Angle generation — 4 executions per concept.

Reads concepts from Layer 3a (data/concepts.json), produces 4 distinct angle
EXECUTIONS per concept. All 4 angles share the same big idea + narrative spine
but vary in mechanic — different ways to film/render the same concept.

Each angle output includes per-second shot prompts an AI image/video model can
render directly (no post-hoc human direction needed).

Run:
  venv/bin/python3 layer3/angle_generation.py
Output:
  data/angles.json
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from common.tracing import log_event, new_trace_id, timed  # noqa: E402

from gemini_client import generate

CONCEPTS_PATH = Path(__file__).parent.parent / "data" / "concepts.json"
OUT_PATH = Path(__file__).parent.parent / "data" / "angles.json"

ANGLES_PER_CONCEPT = 4

# ── Prompts ───────────────────────────────────────────────────────────────────

ANGLE_SYSTEM = (
    "You are a senior performance creative for an Indian D2C skincare/haircare brand, "
    "writing AI-generated 15-second Meta ads. You take a CONCEPT (big idea + narrative "
    "spine) and produce 4 distinct EXECUTIONS — different ways to film the same idea. "
    "All 4 angles share the same protagonist, world, and big idea. They vary in shot "
    "mechanic, hook line, and pacing.\n\n"
    "Every shot must be renderable by an AI image/video model (Wan 2.1, Sora, Kling). "
    "That means:\n"
    "- ONE person on camera (multi-person scenes break)\n"
    "- ONE consistent location per scene\n"
    "- Concrete filmable description (camera angle, lighting, expression, action)\n"
    "- 15 seconds total, broken into 4 segments of ~3-4s each\n\n"
    "VISUAL AESTHETIC (always):\n"
    "Real Indian woman 20-35, natural everyday look, minimal makeup, soft natural glow, "
    "imperfect skin texture. iPhone selfie register, warm indoor lighting (bedroom/bathroom), "
    "soft shadows, cozy intimate background. Like a friend on camera — not a model."
)

ANGLE_PROMPT = """\
CONCEPT: {concept_id}
Big idea: {big_idea}

Narrative spine:
- Setup (0-3s): {setup}
- Turn (3-8s):  {turn}
- Landing (8-15s): {landing}

World:        {world}
Protagonist:  {protagonist}
Tone:         {tone}
Visual signature: {visual_signature}
Default story device: {story_device}
Anchored sub-pain: "{anchored_sub_pain}"
Matched product:   {matched_product}

Generate {n} DISTINCT angle EXECUTIONS. All 4 share the big idea above. They vary in:
- The HOOK LINE (different ways to open the same story)
- The shot mechanic (different camera moves / story devices)
- The pacing (some are slow burn, some are punchy)

For each angle, output JSON:

{{
  "angle_id": "ang-<concept_id>-<short-execution-slug>",
  "concept_id": "{concept_id}",
  "hook":          "first 3s spoken/displayed (≤12 words, Indian-layman voice)",
  "story_device":  "one of: voice_over_confessional | split_screen_compare | whip_pan_demo | friend_phone_reaction | calendar_progression | mirror_monologue | product_unboxing_demo | before_after_with_lower_third",
  "emotion_arc":   "e.g. 'frustration → relief', 'skeptical → convinced'",
  "shot_prompts": [
    {{"t_start": 0,  "t_end": 3,  "shot": "concrete prompt for an AI video model — camera, action, expression, lighting, framing"}},
    {{"t_start": 3,  "t_end": 7,  "shot": "..."}},
    {{"t_start": 7,  "t_end": 12, "shot": "..."}},
    {{"t_start": 12, "t_end": 15, "shot": "..."}}
  ],
  "voiceover_script": [
    {{"t_start": 0,  "t_end": 3,  "line": "what's said aloud, Indian-English layman, 1 sentence max"}},
    {{"t_start": 3,  "t_end": 7,  "line": "..."}},
    {{"t_start": 7,  "t_end": 12, "line": "..."}},
    {{"t_start": 12, "t_end": 15, "line": "CTA — concrete and low-friction"}}
  ],
  "text_overlays": [
    {{"t_start": 0,  "t_end": 3,  "text": "≤4 words, large bold caption, NOT translation of voiceover"}},
    ...
  ],
  "rationale": "ONE sentence on why this execution works for this user better than alternatives"
}}

Rules:
- Hook line: must be specific to this execution, not a generic restatement of the big idea
- Shot prompts: must be a single, concrete, renderable description per beat
- Voiceover: layman Indian English, no jargon, no brand names
- Text overlays: pattern-interrupt phrasing, NOT a literal subtitle
- Return ONLY a JSON array of {n} angles. No markdown.
"""


def generate_angles_for_concept(concept: dict, trace_id: str | None = None) -> list[dict]:
    spine = concept.get("narrative_spine", {})
    prompt = ANGLE_PROMPT.format(
        concept_id=concept["concept_id"],
        big_idea=concept["big_idea"],
        setup=spine.get("setup_problem", ""),
        turn=spine.get("turn_insight", ""),
        landing=spine.get("landing", ""),
        world=concept.get("world", ""),
        protagonist=concept.get("protagonist", ""),
        tone=concept.get("tone", ""),
        visual_signature=concept.get("visual_signature", ""),
        story_device=concept.get("story_device", ""),
        anchored_sub_pain=concept.get("anchored_sub_pain", ""),
        matched_product=concept.get("matched_product", ""),
        n=ANGLES_PER_CONCEPT,
    )

    with timed("layer3.generate_angles", trace_id=trace_id,
               concept_id=concept.get("concept_id"),
               theme_id=concept.get("theme_id")) as ev:
        result = generate({
            "system": ANGLE_SYSTEM,
            "prompt": prompt,
            "model": "gemini-3.1-pro-preview",
            "response_mime_type": "application/json",
        })

        if not result.get("ok"):
            ev.set(success=False, error="generate_returned_not_ok")
            return []
        try:
            angles = json.loads(result["text"])
            if not isinstance(angles, list):
                ev.set(success=False, error="non_list_response")
                return []
            for a in angles:
                # Inherit context from the concept
                a["theme_id"] = concept.get("theme_id")
                a["core_theme"] = concept.get("core_theme")
                a["big_idea"] = concept.get("big_idea")
                a["world"] = concept.get("world")
                a["protagonist"] = concept.get("protagonist")
                a["matched_product"] = concept.get("matched_product")
                a["anchored_sub_pain"] = concept.get("anchored_sub_pain")
                a["theme_frequency"] = concept.get("theme_frequency")
                a["trace_id"] = trace_id
            ev.set(success=True, n_angles=len(angles))
            return angles
        except Exception as e:
            ev.set(success=False, error="json_parse_failed", error_msg=str(e)[:200])
            print(f"  Parse error for {concept.get('concept_id')}: {e}")
            return []


def main():
    if not CONCEPTS_PATH.exists():
        print(f"ERROR: {CONCEPTS_PATH} does not exist. Run Layer 3a (concept_generation.py) first.")
        return

    concepts = json.loads(CONCEPTS_PATH.read_text())
    trace_id = new_trace_id("layer3b")
    print(f"Layer 3b: Angle Generation  [trace_id={trace_id}]")
    print(f"  Loaded {len(concepts)} concepts from {CONCEPTS_PATH}\n")
    log_event("layer3", "angle_run_start", trace_id=trace_id, n_concepts=len(concepts))

    all_angles = []
    for i, concept in enumerate(concepts):
        print(f"  [{i+1}/{len(concepts)}] {concept.get('concept_id', '?')} :: {concept.get('big_idea', '')[:60]} ...")
        angles = generate_angles_for_concept(concept, trace_id=trace_id)
        for a in angles:
            print(f"    → {a.get('angle_id', '?')} :: {a.get('hook', '')[:60]}")
        all_angles.extend(angles)
        time.sleep(0.5)

    log_event("layer3", "angle_run_complete", trace_id=trace_id,
              n_angles=len(all_angles), n_concepts=len(concepts))
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(all_angles, indent=2, ensure_ascii=False))
    print(f"\nSaved {len(all_angles)} angles → {OUT_PATH}")

    # Print samples
    print("\n" + "=" * 70)
    print("SAMPLE ANGLES (first 4)")
    print("=" * 70)
    for a in all_angles[:4]:
        print(f"\n[{a.get('angle_id', '?')}]")
        print(f"  Big idea: {a.get('big_idea', '')}")
        print(f"  Hook:     {a.get('hook', '')}")
        print(f"  Device:   {a.get('story_device', '')}  arc: {a.get('emotion_arc', '')}")
        print(f"  Shots:")
        for sp in a.get("shot_prompts", []):
            print(f"    [{sp.get('t_start')}-{sp.get('t_end')}s] {sp.get('shot', '')[:120]}")


if __name__ == "__main__":
    main()
