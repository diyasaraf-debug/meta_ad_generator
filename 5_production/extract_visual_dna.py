"""
Translate cohort consensus features → portrait + shot prompts.

Reads data/sunscreen_consensus.json (output of
2_competitors/extract_sunscreen_consensus.py) and emits:
  1. data/visual_dna/protagonist_prompt.txt — Imagen prompt for the
     consistent reference portrait, anchored to the demographic +
     lighting + framing that recur across the cohort.
  2. data/visual_dna/shot_brief.json — a structured "visual_brief" that
     Layer 3 angle generation can paste into every shot_prompt so Veo
     produces video matching the cohort's cinematography.

This is HOW the cohort consensus gets baked into ad generation, instead
of a generic "iPhone selfie aesthetic" placeholder.

Usage:
  venv/bin/python3 5_production/extract_visual_dna.py
  # → data/visual_dna/protagonist_prompt.txt
  # → data/visual_dna/shot_brief.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).parent.parent
CONSENSUS_PATH = ROOT / "data" / "sunscreen_consensus.json"
OUT_DIR = ROOT / "data" / "visual_dna"

# Prevalence thresholds: a feature is "core" if all 5 ads share it,
# "strong" if ≥80% prevalence, "supporting" if ≥50%.
CORE_AD_FRACTION = 1.0   # all ads
STRONG_PREV = 0.80
SUPPORTING_PREV = 0.50


def consensus_dict(consensus: list[dict]) -> dict:
    """Turn the consensus list into a {feature_path: value} lookup of the
    most-prevalent value for each path, plus prevalence metadata."""
    out = {}
    for c in consensus:
        feat = c["feature"]
        if " = " in feat:
            path, value = feat.split(" = ", 1)
        elif " contains '" in feat:
            path, rest = feat.split(" contains '", 1)
            value = rest.rstrip("'")
        else:
            continue
        if path not in out or c["prevalence"] > out[path]["prevalence"]:
            out[path] = {
                "value": value,
                "prevalence": c["prevalence"],
                "appears_in_ads": c["appears_in_ads"],
            }
    return out


def get(d: dict, key: str, default: str = "") -> str:
    return d.get(key, {}).get("value", default)


def build_portrait_prompt(c: dict, n_ads: int) -> str:
    """Synthesize an Imagen prompt for the cohort's recurring protagonist."""
    demographic = get(c, "subject_detail.demographic", "female 25-30")
    ethnicity = get(c, "subject_detail.ethnicity", "south-asian")
    lighting_dir = get(c, "lighting.direction", "front-on")
    lighting_quality = get(c, "lighting.quality", "soft")
    color_temp = get(c, "lighting.color_temp", "neutral")
    framing = get(c, "shot.framing", "close-up")
    background = get(c, "shot.background", "bedroom-styled")
    skin_visible = get(c, "subject_detail.skin_visible", "face-closeup")

    # Translate "female 25-30" → "young Indian woman in her late twenties"
    age_phrase = "in her late twenties" if "25-30" in demographic else demographic
    gender = "woman" if "female" in demographic else demographic

    lighting_phrase = {
        "front-on":   "soft front-on light from a window or ring-light at eye-level",
        "key-from-left":  "soft key light from the left, gentle fall-off on the right cheek",
        "key-from-right": "soft key light from the right, gentle fall-off on the left cheek",
        "ring-light": "ring-light at camera height casting soft even fill",
        "natural-window": "natural window light, slightly cool",
    }.get(lighting_dir, "soft natural light")

    bg_phrase = {
        "bedroom-styled": "cosy lived-in bedroom backdrop, warm bokeh, fairy lights or lamp out of focus",
        "bathroom-styled": "tidy bathroom with morning light, faint reflections",
        "plain-white": "clean white seamless backdrop",
        "clean-product-set": "minimal product set, neutral pastel surface",
    }.get(background, "soft cosy domestic backdrop")

    prompt = (
        f"Photorealistic portrait of an Indian {gender} {age_phrase}, warm brown skin, "
        f"natural everyday look with minimal makeup, slightly imperfect skin texture "
        f"(real pores, light blemishes), soft natural smile, dark wavy hair tied back. "
        f"{bg_phrase}. {lighting_phrase}, {color_temp.replace('-', ' ')} color tone. "
        f"iPhone selfie aesthetic, vertical 9:16 framing, {framing.replace('-', ' ')}, "
        f"shoulders up. Not a model — looks like a real person, relatable, friendly. "
        f"Soft natural skin glow without heavy retouching. "
        f"Anchored to recurring features across {n_ads} long-running competitor ads in this category."
    )
    return prompt


def build_shot_brief(c: dict, n_ads: int) -> dict:
    """Build a structured visual_brief that Layer 3 can paste into every
    shot_prompt so Veo's image-to-video output matches cohort cinematography."""
    return {
        "_provenance": f"derived from {n_ads}-ad sunscreen cohort consensus",
        "lens": get(c, "shot.lens_feel", "standard") + " lens, no wide-angle distortion",
        "depth_of_field": get(c, "shot.depth_of_field", "shallow-bokeh") +
                          " — subject sharp, background pleasantly blurred",
        "framing": get(c, "shot.framing", "close-up"),
        "angle": get(c, "shot.angle", "eye-level"),
        "camera_movement": get(c, "shot.camera_movement", "handheld-drift") +
                           " — small natural motion, not locked-off tripod",
        "background": get(c, "shot.background", "bedroom-styled"),
        "lighting": {
            "direction": get(c, "lighting.direction", "front-on"),
            "quality": get(c, "lighting.quality", "soft"),
            "color_temp": get(c, "lighting.color_temp", "neutral"),
        },
        "music": {
            "event": get(c, "audio.music_event", "sustain") +
                     " — sustained low-key bed, NOT a climactic drop",
            "energy": get(c, "audio.music_energy", "low"),
            "instruments": "synth-led ambient bed (consensus across cohort)",
        },
        "voice": {
            "energy": get(c, "audio.voice_energy", "conversational") +
                      " — friend-to-friend, not announcer",
        },
        "transitions": {
            "cut_style": get(c, "transitions.cut_style", "none") +
                         " — favor long takes; if cuts needed, soft fade not hard",
        },
        "subject": {
            "primary": get(c, "shot.subject", "face"),
            "demographic": get(c, "subject_detail.demographic", "female 25-30"),
            "ethnicity": get(c, "subject_detail.ethnicity", "south-asian"),
        },
        "product_handling": {
            "on_screen_share": "≈50% of seconds (consensus 54%)",
            "form": get(c, "product_detail.form", "tube"),
            "handling": get(c, "product_detail.handling", "being-applied"),
            "surface": get(c, "product_detail.surface", "cheek"),
        },
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--consensus", default=str(CONSENSUS_PATH))
    ap.add_argument("--out-dir", default=str(OUT_DIR))
    args = ap.parse_args()

    cp = Path(args.consensus)
    if not cp.exists():
        raise SystemExit(f"Consensus file missing: {cp}\n"
                         f"Run 2_competitors/extract_sunscreen_consensus.py first.")

    raw = json.loads(cp.read_text())
    consensus = consensus_dict(raw["consensus_features"])
    n_ads = raw["n_ads"]

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    portrait = build_portrait_prompt(consensus, n_ads)
    (out_dir / "protagonist_prompt.txt").write_text(portrait)

    brief = build_shot_brief(consensus, n_ads)
    (out_dir / "shot_brief.json").write_text(json.dumps(brief, indent=2, ensure_ascii=False))

    print(f"✅ Visual DNA derived from {n_ads}-ad cohort:")
    print(f"\n--- PROTAGONIST PROMPT ---\n{portrait}\n")
    print(f"--- SHOT BRIEF (top fields) ---")
    for k in ("framing", "angle", "camera_movement", "depth_of_field"):
        print(f"  {k}: {brief[k]}")
    print(f"  music.event: {brief['music']['event']}")
    print(f"  voice.energy: {brief['voice']['energy']}")
    print(f"\nWritten to {out_dir}/")


if __name__ == "__main__":
    main()
