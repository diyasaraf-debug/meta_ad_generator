"""
Layer 3b: Execution-variant generation — 4 variants per concept.

Historical note: this file is still named "angle_generation.py", but the
records emitted here are EXECUTION variants, not visual camera-angle studies.
Each output shares the same big idea + narrative spine and varies in hook,
story device, pacing, and beat-level shot plan. A separate visual-angle
exploration layer is expected to sit later in the pipeline.

Reads concepts from Layer 3a (data/concepts.json), produces 4 distinct
execution variants per concept. All 4 share the same big idea + narrative
spine but vary in mechanic — different ways to film/render the same concept.

When data/visual_dna/shot_brief.json exists, the cohort-grounded cinematography
(framing, lighting direction, camera movement, music event, etc.) is injected
into the Gemini prompt so every shot_prompt inherits the consensus visual DNA
of the long-running ads in the category.

Run:
  venv/bin/python3 3_creative/angle_generation.py [--theme th-004] [--concept-ids con-x con-y]
Output:
  data/execution_variants.json
  data/angles.json (legacy compatibility mirror)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from common.tracing import log_event, new_trace_id, timed  # noqa: E402

from common.gemini_text import generate  # noqa: E402

CONCEPTS_PATH = Path(__file__).parent.parent / "data" / "concepts.json"
OUT_PATH = Path(__file__).parent.parent / "data" / "execution_variants.json"
LEGACY_OUT_PATH = Path(__file__).parent.parent / "data" / "angles.json"
BRIEF_PATH = Path(__file__).parent.parent / "data" / "visual_dna" / "shot_brief.json"
EXECUTION_LIBRARY_PATH = Path(__file__).parent.parent / "data" / "execution_variant_library.json"

ANGLES_PER_CONCEPT = 4
MAX_GENERATE_RETRIES = 3
STATUS_PATH = Path(__file__).parent.parent / "data" / "execution_variant_generation_status.json"

# ── Prompts ───────────────────────────────────────────────────────────────────

ANGLE_SYSTEM = (
    "You are a senior performance creative for an Indian D2C skincare/haircare brand, "
    "writing AI-generated 15-second Meta ads. You take a CONCEPT (big idea + narrative "
    "spine) and produce 4 distinct EXECUTIONS — different ways to film the same idea. "
    "All 4 execution variants share the same protagonist, world, and big idea. They vary in shot "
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
{brief_block}
Generate {n} DISTINCT execution variants. All 4 share the big idea above. They vary in:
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
- Shot prompts MUST inherit cinematography from the COHORT BRIEF above (when present): every shot description must explicitly include framing, camera angle, lighting direction, depth-of-field, camera movement, and color tone consistent with the brief. Do not default to generic "iPhone selfie close-up" — match the cohort.
- Voiceover: layman Indian English, no jargon, no brand names. Voice energy must match the cohort brief (if present).
- Music event/energy must align with the cohort brief — do not invent dramatic drops if the cohort uses sustained beds.
- Text overlays: pattern-interrupt phrasing, NOT a literal subtitle
- Return ONLY a JSON array of {n} angles. No markdown.
"""


def _load_execution_variant_library() -> list[dict]:
    if not EXECUTION_LIBRARY_PATH.exists():
        return []
    try:
        return json.loads(EXECUTION_LIBRARY_PATH.read_text()).get("variants", [])
    except Exception:
        return []


def _format_execution_priors_block(concept: dict) -> str:
    variants = _load_execution_variant_library()
    if not variants:
        return ""

    primary_category = concept.get("primary_category")
    ref_ids = set(concept.get("reference_execution_variant_ids") or [])
    matched = []
    if ref_ids:
        matched = [v for v in variants if v.get("execution_variant_id") in ref_ids]
    if not matched and primary_category:
        matched = [v for v in variants if v.get("category") == primary_category]
    if not matched:
        matched = [v for v in variants if v.get("intent") == "conversion"]
    if not matched:
        return ""

    parts = [
        "\n────────────────────────────────────────────────────",
        "EXECUTION PRIORS — derived from competitor execution archetypes",
        "Borrow the structure and pacing logic when relevant, but do not copy any single ad.",
        "────────────────────────────────────────────────────",
    ]
    for variant in matched[:2]:
        sig = variant.get("execution_signature", {})
        parts.append(
            f"[{variant.get('execution_variant_id')}, n={variant.get('n_reference_ads', '?')} reference ads]"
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
        parts.append(
            "  Timing priors: "
            f"hook median={hook_t.get('median', '?')}s | "
            f"reveal median={reveal_t.get('median', '?')}s | "
            f"cuts/15s median={cuts.get('median', '?')}"
        )
        for bullet in variant.get("winning_patterns", [])[:3]:
            parts.append(f"  • {bullet}")
    return "\n".join(parts) + "\n"


def _format_brief_block(brief: dict | None) -> str:
    """Render the visual DNA brief as a directive block injected into the prompt."""
    if not brief:
        return ""
    lighting = brief.get("lighting", {})
    music = brief.get("music", {})
    voice = brief.get("voice", {})
    transitions = brief.get("transitions", {})
    subject = brief.get("subject", {})
    handling = brief.get("product_handling", {})
    return (
        "\n────────────────────────────────────────────────────\n"
        f"COHORT BRIEF — derived from long-running ads in category\n"
        f"  ({brief.get('_provenance', 'cohort consensus')})\n"
        "────────────────────────────────────────────────────\n"
        "Every shot_prompt below MUST inherit these specs explicitly.\n"
        f"  Lens / DOF:        {brief.get('lens', '?')} | {brief.get('depth_of_field', '?')}\n"
        f"  Framing:           {brief.get('framing', '?')}\n"
        f"  Camera angle:      {brief.get('angle', '?')}\n"
        f"  Camera movement:   {brief.get('camera_movement', '?')}\n"
        f"  Background:        {brief.get('background', '?')}\n"
        f"  Lighting direction:{lighting.get('direction', '?')}\n"
        f"  Lighting quality:  {lighting.get('quality', '?')}\n"
        f"  Color temp:        {lighting.get('color_temp', '?')}\n"
        f"  Music event:       {music.get('event', '?')}\n"
        f"  Music energy:      {music.get('energy', '?')}\n"
        f"  Music instruments: {music.get('instruments', '?')}\n"
        f"  Voice energy:      {voice.get('energy', '?')}\n"
        f"  Cut style:         {transitions.get('cut_style', '?')}\n"
        f"  Subject demo:      {subject.get('demographic', '?')} | {subject.get('ethnicity', '?')}\n"
        f"  Product handling:  form={handling.get('form', '?')} | "
                            f"handling={handling.get('handling', '?')} | "
                            f"surface={handling.get('surface', '?')} | "
                            f"on-screen ≈{handling.get('on_screen_share', '?')}\n"
        "Concrete shot_prompt phrasing requirement: each shot must include\n"
        "explicit phrases for framing, lighting direction, camera movement, and DOF.\n"
        "Example: 'Close-up, eye-level, soft front-on light with neutral color tone, shallow bokeh, slight handheld drift — woman applies cream to cheek.'\n"
    )


def generate_angles_for_concept(concept: dict, brief: dict | None = None,
                                 trace_id: str | None = None) -> list[dict]:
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
        brief_block=_format_brief_block(brief),
        n=ANGLES_PER_CONCEPT,
    ) + _format_execution_priors_block(concept)

    with timed("layer3.generate_angles", trace_id=trace_id,
               concept_id=concept.get("concept_id"),
               theme_id=concept.get("theme_id")) as ev:
        last_error = None
        for attempt in range(1, MAX_GENERATE_RETRIES + 1):
            try:
                result = generate({
                    "system": ANGLE_SYSTEM,
                    "prompt": prompt,
                    "model": "gemini-3.1-pro-preview",
                    "response_mime_type": "application/json",
                    "timeout_sec": 240,
                })
            except KeyboardInterrupt:
                raise
            except Exception as e:
                last_error = f"generate_exception: {str(e)[:200]}"
                print(f"    attempt {attempt}/{MAX_GENERATE_RETRIES} failed for {concept.get('concept_id')}: {e}")
                if attempt < MAX_GENERATE_RETRIES:
                    time.sleep(2 * attempt)
                continue

            if not result.get("ok"):
                last_error = "generate_returned_not_ok"
                print(f"    attempt {attempt}/{MAX_GENERATE_RETRIES} returned not-ok for {concept.get('concept_id')}")
                if attempt < MAX_GENERATE_RETRIES:
                    time.sleep(2 * attempt)
                continue
            try:
                angles = json.loads(result["text"])
                if not isinstance(angles, list):
                    last_error = "non_list_response"
                    if attempt < MAX_GENERATE_RETRIES:
                        time.sleep(2 * attempt)
                        continue
                    ev.set(success=False, error="non_list_response")
                    return []
                for a in angles:
                    a["theme_id"] = concept.get("theme_id")
                    a["core_theme"] = concept.get("core_theme")
                    a["primary_category"] = concept.get("primary_category")
                    a["big_idea"] = concept.get("big_idea")
                    a["world"] = concept.get("world")
                    a["protagonist"] = concept.get("protagonist")
                    a["matched_product"] = concept.get("matched_product")
                    a["anchored_sub_pain"] = concept.get("anchored_sub_pain")
                    a["theme_frequency"] = concept.get("theme_frequency")
                    a["reference_execution_variant_ids"] = concept.get("reference_execution_variant_ids", [])
                    a["trace_id"] = trace_id
                ev.set(success=True, n_angles=len(angles), attempts=attempt)
                return angles
            except Exception as e:
                last_error = f"json_parse_failed: {str(e)[:200]}"
                print(f"    parse attempt {attempt}/{MAX_GENERATE_RETRIES} failed for {concept.get('concept_id')}: {e}")
                if attempt < MAX_GENERATE_RETRIES:
                    time.sleep(2 * attempt)
                    continue

        ev.set(success=False, error=last_error or "unknown_generation_failure")
        return []


def merge_angle_records(existing: list[dict], new_records: list[dict]) -> list[dict]:
    new_ids = {a.get("angle_id") for a in new_records}
    return [e for e in existing if e.get("angle_id") not in new_ids] + new_records


def write_outputs(out_path: Path, angle_records: list[dict], merge: bool) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = angle_records
    if merge and out_path.exists():
        existing = json.loads(out_path.read_text())
        payload = merge_angle_records(existing, angle_records)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    if out_path.resolve() != LEGACY_OUT_PATH.resolve():
        LEGACY_OUT_PATH.write_text(out_path.read_text())


def write_status(trace_id: str, completed: list[str], failed: list[str], running: str | None = None) -> None:
    STATUS_PATH.write_text(json.dumps({
        "trace_id": trace_id,
        "running_concept_id": running,
        "completed_concept_ids": completed,
        "failed_concept_ids": failed,
        "updated_at": time.time(),
    }, indent=2, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--theme", help="Run only on concepts with this theme_id (e.g. th-004)")
    ap.add_argument("--concept-ids", nargs="+", help="Run only on these specific concept_ids")
    ap.add_argument("--brief", default=str(BRIEF_PATH),
                    help="Path to shot_brief.json (cohort visual DNA). Skip if missing.")
    ap.add_argument("--out", default=str(OUT_PATH))
    ap.add_argument("--merge", action="store_true",
                    help="Merge new angles into existing OUT_PATH instead of overwriting")
    args = ap.parse_args()

    if not CONCEPTS_PATH.exists():
        print(f"ERROR: {CONCEPTS_PATH} does not exist. Run Layer 3a (concept_generation.py) first.")
        return

    concepts = json.loads(CONCEPTS_PATH.read_text())
    if args.theme:
        concepts = [c for c in concepts if c.get("theme_id") == args.theme]
    if args.concept_ids:
        concepts = [c for c in concepts if c.get("concept_id") in args.concept_ids]
    if not concepts:
        print(f"No concepts matched filter (theme={args.theme}, concept_ids={args.concept_ids})")
        return

    brief = None
    bp = Path(args.brief)
    if bp.exists():
        brief = json.loads(bp.read_text())
        print(f"  Loaded cohort brief from {bp.name} (provenance: {brief.get('_provenance','?')})")
    else:
        print(f"  No brief at {bp} — falling back to generic visual aesthetic")

    trace_id = new_trace_id("layer3b")
    print(f"Layer 3b: Angle Generation  [trace_id={trace_id}]")
    print(f"  Loaded {len(concepts)} concept(s) for this run\n")
    log_event("3_creative", "angle_run_start", trace_id=trace_id, n_concepts=len(concepts),
              theme=args.theme, concept_ids=args.concept_ids, brief_used=bool(brief))

    all_angles = []
    out_path = Path(args.out)
    completed_concepts: list[str] = []
    failed_concepts: list[str] = []
    write_status(trace_id, completed_concepts, failed_concepts, running=None)
    for i, concept in enumerate(concepts):
        concept_id = concept.get("concept_id", "?")
        write_status(trace_id, completed_concepts, failed_concepts, running=concept_id)
        print(f"  [{i+1}/{len(concepts)}] {concept.get('concept_id', '?')} :: {concept.get('big_idea', '')[:60]} ...")
        try:
            angles = generate_angles_for_concept(concept, brief=brief, trace_id=trace_id)
        except KeyboardInterrupt:
            if all_angles:
                write_outputs(out_path, all_angles, merge=args.merge)
                print(f"\nCheckpointed {len(all_angles)} execution variants before interrupt -> {out_path}")
            write_status(trace_id, completed_concepts, failed_concepts, running=concept_id)
            raise
        except Exception as exc:
            print(f"    ! generation failed for {concept.get('concept_id', '?')}: {exc}")
            log_event(
                "3_creative",
                "angle_run_concept_failed",
                trace_id=trace_id,
                concept_id=concept.get("concept_id"),
                theme_id=concept.get("theme_id"),
                error=str(exc)[:300],
            )
            failed_concepts.append(concept_id)
            write_status(trace_id, completed_concepts, failed_concepts, running=None)
            continue
        for a in angles:
            print(f"    → {a.get('angle_id', '?')} :: {a.get('hook', '')[:60]}")
        all_angles.extend(angles)
        if angles:
            completed_concepts.append(concept_id)
        else:
            failed_concepts.append(concept_id)
        write_outputs(out_path, all_angles, merge=args.merge)
        print(f"    checkpoint -> {out_path} ({len(all_angles)} execution variants so far)")
        write_status(trace_id, completed_concepts, failed_concepts, running=None)
        time.sleep(0.5)

    log_event("3_creative", "angle_run_complete", trace_id=trace_id,
              n_angles=len(all_angles), n_concepts=len(concepts))
    write_outputs(out_path, all_angles, merge=args.merge)
    print(f"\nSaved {len(all_angles)} angles → {out_path}")
    if out_path.resolve() != LEGACY_OUT_PATH.resolve():
        print(f"Mirrored legacy compatibility file → {LEGACY_OUT_PATH}")
    write_status(trace_id, completed_concepts, failed_concepts, running=None)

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
