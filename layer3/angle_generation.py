"""
Layer 3: Angle Generation
Reads themed insights from Layer 1, generates 3-5 ad angles per theme using Gemini Pro.
Each angle: hook, visual brief, emotion arc, format, rationale.
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from common.tracing import log_event, new_trace_id, timed  # noqa: E402

from gemini_client import generate

INSIGHTS_PATH = Path(__file__).parent.parent / "data" / "insights.json"
OUT_PATH = Path(__file__).parent.parent / "data" / "angles.json"

ANGLES_PER_THEME = 4  # how many angle variants per pain theme

# ── Prompts ───────────────────────────────────────────────────────────────────

ANGLE_SYSTEM = (
    "You are a senior performance creative for an Indian skincare/haircare D2C brand. "
    "You write Meta ad angles that win on first scroll: hook, visual, emotion, format. "
    "You respect the actual user pain — never sanitize it.\n\n"
    "DEFAULT VISUAL AESTHETIC for every visual_brief unless explicitly overridden:\n"
    "- Talent: realistic Indian woman (20-35), natural everyday look, minimal makeup, "
    "slightly imperfect skin texture, soft natural glow. NOT studio-polished, NOT a model.\n"
    "- Camera: UGC selfie or influencer style, iPhone aesthetic, NOT DSLR.\n"
    "- Lighting: warm indoor (bedroom/bathroom register), soft shadows, NOT studio key-lit.\n"
    "- Background: cozy and intimate (a softly blurred lamp is a good cue), NOT a white backdrop or commercial set.\n"
    "- Mood: relatable, natural, like a friend on the other side of the camera.\n"
    "Override this default ONLY when the angle's mechanic specifically requires a different register "
    "(e.g. dermatologist-credibility format)."
)

ANGLE_PROMPT = """\
THEME: {core_theme}

REAL USER PAIN (their words):
{sub_pains}

PRODUCT FIT (top matches from our portfolio):
{products}

Generate {n} distinct Meta ad angles for this theme. Each angle must be:
- Anchored in ONE specific sub-pain above (not a generic version)
- Buildable as a 15-second UGC ad on a phone
- Distinct from the other angles in mechanic, format, or emotional arc

For each angle, output JSON with these fields:
- "angle_id": short slug like "ang-acne-late-night-mirror"
- "hook": first 3 seconds, what the user says/sees. ≤12 words. In Indian-layman voice.
- "visual_brief": one sentence describing the opening shot. Concrete.
  e.g. "close-up of woman frowning at mirror, 11pm, bathroom light, no filter"
- "emotion_arc": "frustration → relief", "embarrassment → confidence",
  "exhausted → hopeful", "skeptical → convinced", etc.
- "format": pick one — "UGC_demo", "before_after", "talking_head_confession",
  "product_reveal", "myth_bust", "transformation_diary", "side_by_side_test"
- "anchored_sub_pain": the exact sub-pain text (verbatim) this angle addresses
- "matched_product": the product name from the list above this angle would feature
- "rationale": one sentence on WHY this angle should work for this audience

Return ONLY a JSON array of {n} angles. No markdown, no prose.
"""


def generate_angles_for_theme(theme: dict, trace_id: str | None = None) -> list[dict]:
    sub_pains_block = "\n".join(
        f'- ({sp["cluster_size"]}) {sp["user_voice"]}'
        for sp in theme["sub_pains"][:6]
    )
    products_block = "\n".join(
        f'- [{p["brand"]}] {p["name"]} (fit={p["score"]})'
        for p in theme["matched_products"][:5]
    )

    prompt = ANGLE_PROMPT.format(
        core_theme=theme["core_theme"],
        sub_pains=sub_pains_block,
        products=products_block,
        n=ANGLES_PER_THEME,
    )

    with timed("layer3.generate_angles", trace_id=trace_id,
               theme_id=theme.get("theme_id"),
               core_theme=theme.get("core_theme"),
               n_sub_pains=len(theme.get("sub_pains", []))) as ev:
        result = generate({
            "system": ANGLE_SYSTEM,
            "prompt": prompt,
            "model": "gemini-3.1-pro-preview",
            "response_mime_type": "application/json",
        })

        if not result.get("ok"):
            ev.set(success=False, error="generate_returned_not_ok",
                   fallback_used="empty_list")
            return []
        try:
            angles = json.loads(result["text"])
            if not isinstance(angles, list):
                ev.set(success=False, error="non_list_response",
                       fallback_used="empty_list")
                return []
            for a in angles:
                a["theme_id"] = theme["theme_id"]
                a["core_theme"] = theme["core_theme"]
                a["theme_frequency"] = theme["frequency_score"]
                a["trace_id"] = trace_id
            ev.set(success=True, n_angles=len(angles))
            return angles
        except Exception as e:
            ev.set(success=False, error="json_parse_failed", error_msg=str(e)[:200],
                   fallback_used="empty_list")
            print(f"  Parse error for {theme['theme_id']}: {e}")
            return []


def main():
    if not INSIGHTS_PATH.exists():
        print(f"ERROR: {INSIGHTS_PATH} does not exist. Run Layer 1 first.")
        return

    themes = json.loads(INSIGHTS_PATH.read_text())
    trace_id = new_trace_id("layer3")
    print(f"Layer 3: Angle Generation  [trace_id={trace_id}]")
    print(f"  Loaded {len(themes)} themes from {INSIGHTS_PATH}\n")
    log_event("layer3", "run_start", trace_id=trace_id, n_themes=len(themes))

    all_angles = []
    for i, theme in enumerate(themes):
        print(f"  [{i+1}/{len(themes)}] {theme['core_theme']} (n={theme.get('total_units', '?')}) ...")
        angles = generate_angles_for_theme(theme, trace_id=trace_id)
        print(f"    → {len(angles)} angles")
        all_angles.extend(angles)
        time.sleep(0.5)

    log_event("layer3", "run_complete", trace_id=trace_id,
              n_angles=len(all_angles), n_themes=len(themes))
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(all_angles, indent=2, ensure_ascii=False))
    print(f"\nSaved {len(all_angles)} angles → {OUT_PATH}")

    # Print samples
    print("\n" + "=" * 70)
    print("SAMPLE ANGLES")
    print("=" * 70)
    for a in all_angles[:6]:
        print(f"\n[{a.get('angle_id', '?')}] theme: {a.get('core_theme', '?')}")
        print(f"  Hook:    {a.get('hook', '')}")
        print(f"  Visual:  {a.get('visual_brief', '')}")
        print(f"  Arc:     {a.get('emotion_arc', '')}")
        print(f"  Format:  {a.get('format', '')}")
        print(f"  Product: {a.get('matched_product', '')}")
        print(f"  Why:     {a.get('rationale', '')}")


if __name__ == "__main__":
    main()
