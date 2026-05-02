"""
Layer 3c: Visual angle exploration for storyboard / ArtCraft workflows.

This layer exists because "angle" in the product means visual viewpoint,
not marketing execution style. It takes approved execution variants
(preferred) or concepts (fallback) and emits camera-viewpoint variants that
can be staged in ArtCraft, converted into storyboards, or screened before
full video generation.

Output:
  data/visual_angle_variants.json

Each record describes one candidate viewpoint for the same underlying scene:
  - front close-up
  - three-quarter product demo
  - side profile texture shot
  - top-down product handling
  - over-shoulder mirror view

These records are intentionally lightweight. They are the contract between:
  execution planning -> visual blocking / ArtCraft -> storyboard/TRIBE scoring.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from common.tracing import log_event, new_trace_id, timed  # noqa: E402

ROOT = Path(__file__).parent.parent
CONCEPTS_PATH = ROOT / "data" / "concepts.json"
EXECUTIONS_PATH = ROOT / "data" / "execution_variants.json"
LEGACY_EXECUTIONS_PATH = ROOT / "data" / "angles.json"
OUT_PATH = ROOT / "data" / "visual_angle_variants.json"
BRIEF_PATH = ROOT / "data" / "visual_dna" / "shot_brief.json"


ANGLE_PRESETS = [
    {
        "slug": "front-closeup",
        "angle_family": "front",
        "framing": "close-up",
        "camera_angle": "eye-level",
        "lens_feel": "standard",
        "movement": "handheld-drift",
        "subject_priority": "face",
        "best_for": "hook",
        "prompt_template": (
            "Front-facing close-up at eye level, standard lens feel, {movement}, "
            "{lighting}, protagonist fills frame, expression carries the pain clearly."
        ),
        "rationale": "Best for direct emotional connection and immediate hook readability.",
    },
    {
        "slug": "three-quarter-demo",
        "angle_family": "three-quarter",
        "framing": "medium-close-up",
        "camera_angle": "slight three-quarter",
        "lens_feel": "standard",
        "movement": "slow push-in",
        "subject_priority": "face-and-product",
        "best_for": "demo",
        "prompt_template": (
            "Three-quarter medium close-up, slight turn toward camera, {movement}, "
            "{lighting}, product visible in hand while face stays readable."
        ),
        "rationale": "Balances face trust cues with product clarity for demo beats.",
    },
    {
        "slug": "side-profile-texture",
        "angle_family": "side-profile",
        "framing": "close-up",
        "camera_angle": "side profile",
        "lens_feel": "telephoto-compressed",
        "movement": "static",
        "subject_priority": "skin-texture",
        "best_for": "proof",
        "prompt_template": (
            "Side-profile close-up, telephoto compression, {movement}, {lighting}, "
            "skin texture and product application path are the focus."
        ),
        "rationale": "Useful when the proof lives in texture, tan contrast, or application detail.",
    },
    {
        "slug": "top-down-product",
        "angle_family": "top-down",
        "framing": "close-up",
        "camera_angle": "overhead-birds-eye",
        "lens_feel": "macro",
        "movement": "static",
        "subject_priority": "product-handling",
        "best_for": "product-demo",
        "prompt_template": (
            "Top-down macro product shot, overhead viewpoint, {movement}, {lighting}, "
            "hands squeezing, opening, or applying product on a clear surface."
        ),
        "rationale": "Best when the packaging, texture, and handling are the hero cues.",
    },
    {
        "slug": "over-shoulder-mirror",
        "angle_family": "over-shoulder",
        "framing": "medium",
        "camera_angle": "over-shoulder",
        "lens_feel": "standard",
        "movement": "gentle handheld drift",
        "subject_priority": "mirror-action",
        "best_for": "routine",
        "prompt_template": (
            "Over-shoulder mirror shot, medium framing, {movement}, {lighting}, "
            "captures routine realism and product use in a believable bathroom/vanity context."
        ),
        "rationale": "Good for intimate routine beats and everyday realism.",
    },
]


def load_brief(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def build_lighting_phrase(brief: dict | None) -> str:
    if not brief:
        return "soft warm indoor light"
    lighting = brief.get("lighting", {})
    direction = lighting.get("direction", "front-on").replace("-", " ")
    quality = lighting.get("quality", "soft")
    color_temp = lighting.get("color_temp", "neutral").replace("-", " ")
    return f"{quality} {direction} light, {color_temp} color tone"


def scene_id_for(record: dict) -> str:
    if record.get("angle_id"):
        return f"sc-{record.get('angle_id', 'unknown')}"
    return f"sc-{record.get('concept_id', 'unknown')}"


def build_angle_variant(
    record: dict,
    preset: dict,
    brief: dict | None,
    trace_id: str,
    shot: dict | None = None,
    shot_index: int | None = None,
) -> dict:
    lighting = build_lighting_phrase(brief)
    world = record.get("world", "")
    protagonist = record.get("protagonist", "")
    matched_product = record.get("matched_product", "")
    anchored_sub_pain = record.get("anchored_sub_pain", "")
    execution_variant_id = record.get("angle_id")
    shot_prompt = preset["prompt_template"].format(
        movement=preset["movement"],
        lighting=lighting,
    )
    source_shot = shot.get("shot", "") if shot else ""
    source_window = (
        f"{shot.get('t_start', '?')}-{shot.get('t_end', '?')}s" if shot else None
    )
    stem = execution_variant_id or record.get("concept_id", "con")
    angle_variant_id = f"vangle-{stem}-{preset['slug']}"
    if shot_index is not None:
        angle_variant_id = f"{angle_variant_id}-beat-{shot_index+1}"

    return {
        "angle_variant_id": angle_variant_id,
        "scene_id": scene_id_for(record),
        "concept_id": record.get("concept_id"),
        "execution_variant_id": execution_variant_id,
        "theme_id": record.get("theme_id"),
        "core_theme": record.get("core_theme"),
        "big_idea": record.get("big_idea"),
        "world": world,
        "protagonist": protagonist,
        "matched_product": matched_product,
        "anchored_sub_pain": anchored_sub_pain,
        "source_shot_window": source_window,
        "source_shot_prompt": source_shot,
        "angle_family": preset["angle_family"],
        "framing": preset["framing"],
        "camera_angle": preset["camera_angle"],
        "lens_feel": preset["lens_feel"],
        "camera_movement": preset["movement"],
        "subject_priority": preset["subject_priority"],
        "best_for": preset["best_for"],
        "artcraft_blocking_prompt": (
            f"{shot_prompt} Source beat: {source_shot}. World: {world} Protagonist: {protagonist}. "
            f"Matched product: {matched_product}. Pain cue: {anchored_sub_pain}"
        ).strip(),
        "rationale": preset["rationale"],
        "trace_id": trace_id,
    }


def load_source_records() -> tuple[list[dict], str]:
    if EXECUTIONS_PATH.exists():
        return json.loads(EXECUTIONS_PATH.read_text()), "executions"
    if LEGACY_EXECUTIONS_PATH.exists():
        return json.loads(LEGACY_EXECUTIONS_PATH.read_text()), "executions"
    if CONCEPTS_PATH.exists():
        return json.loads(CONCEPTS_PATH.read_text()), "concepts"
    return [], "none"


def generate_variants(record: dict, brief: dict | None, trace_id: str, limit: int) -> list[dict]:
    variants = []
    shot_prompts = record.get("shot_prompts") or []
    if shot_prompts:
        for shot_index, shot in enumerate(shot_prompts):
            for preset in ANGLE_PRESETS[:limit]:
                variants.append(build_angle_variant(record, preset, brief, trace_id, shot=shot, shot_index=shot_index))
        return variants

    for preset in ANGLE_PRESETS[:limit]:
        variants.append(build_angle_variant(record, preset, brief, trace_id))
    return variants


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--concept-id", help="Generate variants only for this concept_id")
    ap.add_argument("--execution-id", help="Generate variants only for this execution angle_id")
    ap.add_argument("--limit-per-concept", type=int, default=len(ANGLE_PRESETS))
    ap.add_argument("--brief", default=str(BRIEF_PATH))
    ap.add_argument("--out", default=str(OUT_PATH))
    args = ap.parse_args()

    records, source_kind = load_source_records()
    if not records:
        print(f"ERROR: no execution_variants.json or concepts.json found. Run Layer 3 first.")
        return

    concepts = records
    if source_kind == "executions" and args.execution_id:
        concepts = [c for c in concepts if c.get("angle_id") == args.execution_id]
    if args.concept_id:
        concepts = [c for c in concepts if c.get("concept_id") == args.concept_id]
    if not concepts:
        print("No concepts matched the requested filter.")
        return

    brief = load_brief(Path(args.brief))
    trace_id = new_trace_id("layer3c")
    print(f"Layer 3c: Visual Angle Exploration  [trace_id={trace_id}]")
    log_event("3_creative", "visual_angle_run_start", trace_id=trace_id, n_concepts=len(concepts), source_kind=source_kind)

    out = []
    for i, concept in enumerate(concepts):
        with timed("layer3.generate_visual_angles", trace_id=trace_id,
                   concept_id=concept.get("concept_id"),
                   theme_id=concept.get("theme_id"),
                   execution_variant_id=concept.get("angle_id")) as ev:
            variants = generate_variants(
                concept,
                brief=brief,
                trace_id=trace_id,
                limit=args.limit_per_concept,
            )
            out.extend(variants)
            ev.set(success=True, n_variants=len(variants))
        label = concept.get("angle_id") or concept.get("concept_id")
        print(f"  [{i+1}/{len(concepts)}] {label} -> {len(variants)} visual angle variants")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False))
    log_event("3_creative", "visual_angle_run_complete", trace_id=trace_id, n_variants=len(out))

    print(f"\nSaved {len(out)} visual angle variants -> {out_path}")


if __name__ == "__main__":
    main()
