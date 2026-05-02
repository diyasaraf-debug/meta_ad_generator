"""
Layer 4: Build a finished 15s ad from one execution variant or approved plan.

Pipeline:
  1. Read data/execution_variants.json, or an approved plan from
     data/approved_generation_plans.jsonl
  2. For each shot_prompt (4 beats): call Veo → save clip
  3. Stitch the 4 clips with FFmpeg
  4. Generate voiceover from voiceover_script via gTTS
  5. Mix voiceover + video
  6. Burn text_overlays as drawtext filters
  7. Save final mp4 to data/generated_ads/<angle_id>.mp4

Run:
  venv/bin/python3 5_production/build_ad.py                       # first angle
  venv/bin/python3 5_production/build_ad.py --angle-id ang-acne-confession
  venv/bin/python3 5_production/build_ad.py --plan-id plan-abc123
  venv/bin/python3 5_production/build_ad.py --no-voice            # skip voiceover
  venv/bin/python3 5_production/build_ad.py --dry-run             # plan, don't call Veo

Cost note (Veo 3.1 Fast at $0.10/sec):
  4 shots × 4s × $0.10 = $1.60 per ad. $300 trial → ~187 ads.
  Set VEO_MODEL=veo-3.1-generate-preview for Lite ($0.05/sec → $0.80/ad → 375 ads).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

from veo_client import generate_video, DEFAULT_MODEL  # noqa: E402
from common.tracing import log_event, new_trace_id, timed  # noqa: E402

ROOT = Path(__file__).parent.parent
EXECUTIONS_PATH = ROOT / "data" / "execution_variants.json"
LEGACY_ANGLES_PATH = ROOT / "data" / "angles.json"
APPROVED_PLANS_PATH = ROOT / "data" / "approved_generation_plans.jsonl"
VISUAL_ANGLES_PATH = ROOT / "data" / "visual_angle_variants.json"
ARTCRAFT_RETURNS_DIR = ROOT / "data" / "artcraft_returns"
OUT_DIR = ROOT / "data" / "generated_ads"


# ── Helpers ───────────────────────────────────────────────────────────────────

def have(*cmds: str) -> bool:
    return all(shutil.which(c) for c in cmds)


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, capture_output=True)


def stitch_clips(clip_paths: list[str], out: str) -> None:
    """Concat clips end-to-end with FFmpeg."""
    if len(clip_paths) == 1:
        shutil.copy(clip_paths[0], out)
        return
    list_file = Path(out).parent / "_concat.txt"
    list_file.write_text("\n".join(f"file '{Path(p).resolve()}'" for p in clip_paths))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
         "-c", "copy", out])
    list_file.unlink(missing_ok=True)


def make_voiceover_vertex(voiceover_script: list[dict], out_path: str,
                           voice: str = "en-IN-Wavenet-A") -> str:
    """Generate voiceover via Vertex AI Text-to-Speech with Indian English voice.
    Uses google-cloud-texttospeech (auth via gcloud ADC).
    Falls back to gTTS if Vertex TTS fails.
    """
    try:
        from google.cloud import texttospeech
        client = texttospeech.TextToSpeechClient()
    except Exception as e:
        print(f"  [warn] Vertex TTS unavailable: {e}; falling back to gTTS")
        return make_voiceover_gtts(voiceover_script, out_path)

    tmpdir = Path(out_path).parent / "_vo_tmp"
    tmpdir.mkdir(parents=True, exist_ok=True)
    parts = []
    for i, line in enumerate(voiceover_script):
        text = (line.get("line") or "").strip()
        if not text:
            continue
        try:
            synthesis_input = texttospeech.SynthesisInput(text=text)
            voice_config = texttospeech.VoiceSelectionParams(
                language_code="en-IN",
                name=voice,
            )
            audio_config = texttospeech.AudioConfig(
                audio_encoding=texttospeech.AudioEncoding.MP3,
                speaking_rate=0.95,
                pitch=0.0,
            )
            response = client.synthesize_speech(
                input=synthesis_input, voice=voice_config, audio_config=audio_config,
            )
            p = tmpdir / f"vo_{i}.mp3"
            p.write_bytes(response.audio_content)
            parts.append(p)
        except Exception as e:
            print(f"  [warn] Vertex TTS failed on line {i}: {e}")
            continue

    if not parts:
        return make_voiceover_gtts(voiceover_script, out_path)

    list_file = tmpdir / "_list.txt"
    list_file.write_text("\n".join(f"file '{p.resolve()}'" for p in parts))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
         "-c", "copy", out_path])
    shutil.rmtree(tmpdir, ignore_errors=True)
    return out_path


def make_voiceover_gtts(voiceover_script: list[dict], out_path: str, lang: str = "en") -> str:
    """Original gTTS fallback (robotic American English — only used if Vertex TTS fails)."""
    from gtts import gTTS
    tmpdir = Path(out_path).parent / "_vo_tmp"
    tmpdir.mkdir(parents=True, exist_ok=True)
    parts = []
    for i, line in enumerate(voiceover_script):
        text = line.get("line", "").strip()
        if not text:
            continue
        p = tmpdir / f"vo_{i}.mp3"
        gTTS(text=text, lang=lang, slow=False).save(str(p))
        parts.append(p)

    if not parts:
        return ""
    list_file = tmpdir / "_list.txt"
    list_file.write_text("\n".join(f"file '{p.resolve()}'" for p in parts))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
         "-c", "copy", out_path])
    shutil.rmtree(tmpdir, ignore_errors=True)
    return out_path


# Keep legacy name as alias for the Vertex version (default voice path)
make_voiceover = make_voiceover_vertex


def add_audio_track(video_in: str, audio_in: str, out: str) -> None:
    """Mux audio onto video, trim to shorter."""
    run(["ffmpeg", "-y", "-i", video_in, "-i", audio_in,
         "-c:v", "copy", "-c:a", "aac", "-shortest", out])


def burn_text_overlays(video_in: str, overlays: list[dict], out: str) -> None:
    """Burn each overlay as a drawtext filter. Falls back to copying video if ffmpeg lacks font support."""
    if not overlays:
        shutil.copy(video_in, out)
        return
    # macOS brew ffmpeg has no fontconfig — must specify fontfile= explicitly
    font_candidates = [
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/HelveticaNeue.ttc",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
    ]
    fontfile = next((f for f in font_candidates if Path(f).exists()), None)

    filters = []
    for ov in overlays:
        text = ov.get("text", "").replace("'", r"\'").replace(":", r"\:")
        if not text:
            continue
        t0, t1 = ov.get("t_start", 0), ov.get("t_end", 3)
        font_part = f"fontfile='{fontfile}':" if fontfile else ""
        filters.append(
            f"drawtext={font_part}text='{text}':"
            f"fontcolor=white:fontsize=64:bordercolor=black:borderw=3:"
            f"x=(w-text_w)/2:y=h-text_h-80:"
            f"enable='between(t,{t0},{t1})'"
        )
    if not filters:
        shutil.copy(video_in, out)
        return
    try:
        run(["ffmpeg", "-y", "-i", video_in, "-vf", ",".join(filters),
             "-c:a", "copy", out])
    except subprocess.CalledProcessError as e:
        print(f"  ⚠ text overlay failed (continuing without): ffmpeg exit {e.returncode}")
        shutil.copy(video_in, out)


# ── Main ──────────────────────────────────────────────────────────────────────

def load_execution_variants() -> list[dict]:
    if EXECUTIONS_PATH.exists():
        return json.loads(EXECUTIONS_PATH.read_text())
    if LEGACY_ANGLES_PATH.exists():
        return json.loads(LEGACY_ANGLES_PATH.read_text())
    sys.exit(
        f"{EXECUTIONS_PATH} not found. Run Layer 3a + 3b first."
    )


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def load_approved_plans() -> list[dict]:
    return load_jsonl(APPROVED_PLANS_PATH)


def load_visual_angle_variants() -> list[dict]:
    if not VISUAL_ANGLES_PATH.exists():
        return []
    return json.loads(VISUAL_ANGLES_PATH.read_text())


def get_plan(plan_id: str | None = None, execution_id: str | None = None) -> dict | None:
    plans = load_approved_plans()
    if not plans:
        return None
    if plan_id:
        for plan in reversed(plans):
            if plan.get("plan_id") == plan_id:
                return plan
        sys.exit(f"plan_id {plan_id} not found in approved_generation_plans.jsonl")
    if execution_id:
        for plan in reversed(plans):
            if plan.get("execution_variant_id") == execution_id:
                return plan
    return plans[-1]


def load_artcraft_return(plan: dict | None) -> dict | None:
    if not plan:
        return None
    path = ARTCRAFT_RETURNS_DIR / plan["plan_id"] / "return.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def shot_windows_for_execution(angle: dict) -> list[str]:
    windows = []
    for shot in angle.get("shot_prompts", []):
        windows.append(f"{shot.get('t_start', '?')}-{shot.get('t_end', '?')}s")
    return windows


def validate_plan(angle: dict, plan: dict | None, visual_variants: list[dict]) -> list[str]:
    if not plan:
        return []
    blockers = []
    selected_ids = plan.get("selected_visual_angle_variant_ids", [])
    if not selected_ids:
        blockers.append("approved plan has no selected visual-angle variants")
        return blockers

    selected_rows = [v for v in visual_variants if v.get("angle_variant_id") in set(selected_ids)]
    if len(selected_rows) != len(selected_ids):
        blockers.append("approved plan references unknown visual-angle variant ids")

    selected_by_beat: dict[str, list[str]] = {}
    for row in selected_rows:
        selected_by_beat.setdefault(row.get("source_shot_window") or "concept-level", []).append(row.get("angle_variant_id"))

    for window in shot_windows_for_execution(angle):
        if not selected_by_beat.get(window):
            blockers.append(f"approved plan is missing a selected visual angle for beat {window}")
    return blockers


def build_artifact_maps(artcraft_return: dict | None) -> tuple[dict[str, list[dict]], dict[str, dict]]:
    beat_map: dict[str, list[dict]] = {}
    variant_map: dict[str, dict] = {}
    if not artcraft_return:
        return beat_map, variant_map
    for artifact in artcraft_return.get("artifacts", []) or []:
        angle_variant_id = artifact.get("angle_variant_id")
        source_window = artifact.get("source_shot_window")
        if angle_variant_id:
            variant_map[angle_variant_id] = artifact
        if source_window:
            beat_map.setdefault(source_window, []).append(artifact)
    return beat_map, variant_map


def build_shot_context_map(plan: dict | None) -> dict[str, list[dict]]:
    if not plan:
        return {}
    selected_ids = set(plan.get("selected_visual_angle_variant_ids", []))
    variants = [
        v for v in load_visual_angle_variants()
        if v.get("angle_variant_id") in selected_ids
    ]
    out: dict[str, list[dict]] = {}
    for v in variants:
        out.setdefault(v.get("source_shot_window") or "concept-level", []).append(v)
    return out


def build_generation_context(plan: dict | None, artcraft_return: dict | None) -> dict:
    frame_paths = []
    if artcraft_return:
        for fp in artcraft_return.get("frames", []):
            p = Path(fp)
            if p.exists():
                frame_paths.append(str(p))
    beat_artifact_map, variant_artifact_map = build_artifact_maps(artcraft_return)
    return {
        "plan": plan,
        "artcraft_return": artcraft_return,
        "shot_context_map": build_shot_context_map(plan),
        "frame_paths": frame_paths,
        "beat_artifact_map": beat_artifact_map,
        "variant_artifact_map": variant_artifact_map,
        "camera_setup_notes": (artcraft_return or {}).get("camera_setup_notes", ""),
        "operator_notes": (artcraft_return or {}).get("operator_notes", ""),
    }


def resolve_shot_anchor(sp: dict, context: dict) -> str | None:
    window = f"{sp.get('t_start', '?')}-{sp.get('t_end', '?')}s"
    related = context.get("shot_context_map", {}).get(window, [])
    variant_artifact_map = context.get("variant_artifact_map", {})
    beat_artifact_map = context.get("beat_artifact_map", {})

    for row in related:
        artifact = variant_artifact_map.get(row.get("angle_variant_id"))
        if artifact:
            frame_path = artifact.get("frame_path")
            if frame_path and Path(frame_path).exists():
                return str(Path(frame_path))
    for artifact in beat_artifact_map.get(window, []):
        frame_path = artifact.get("frame_path")
        if frame_path and Path(frame_path).exists():
            return str(Path(frame_path))
    if context.get("frame_paths"):
        return context["frame_paths"][0]
    return None


def enrich_shot_prompt(sp: dict, context: dict, shot_idx: int) -> str:
    base = sp.get("shot", "")
    if not context.get("plan"):
        return base
    window = f"{sp.get('t_start', '?')}-{sp.get('t_end', '?')}s"
    related = context.get("shot_context_map", {}).get(window, [])
    notes = []
    if related:
        chosen = related[0]
        notes.append(
            "Selected visual angle: "
            f"{chosen.get('angle_family')} / {chosen.get('framing')} / "
            f"{chosen.get('camera_angle')} / {chosen.get('lens_feel')}"
        )
        if chosen.get("source_shot_prompt"):
            notes.append(f"Beat intent: {chosen.get('source_shot_prompt')}")
        artifact = context.get("variant_artifact_map", {}).get(chosen.get("angle_variant_id"))
        if artifact:
            if artifact.get("camera_setup_notes"):
                notes.append(f"Beat camera setup: {artifact.get('camera_setup_notes')}")
            if artifact.get("operator_notes"):
                notes.append(f"Beat operator notes: {artifact.get('operator_notes')}")
    if context.get("camera_setup_notes"):
        notes.append(f"ArtCraft camera setup: {context['camera_setup_notes']}")
    if context.get("operator_notes"):
        notes.append(f"ArtCraft operator notes: {context['operator_notes']}")
    if not notes:
        return base
    return f"{base} {' '.join(notes)}"


def write_build_metadata(
    angle_id: str,
    merged_prompts: list[dict],
    portrait_path: Path,
    use_image_anchor: bool,
    plan: dict | None,
    artcraft_return: dict | None,
    shot_anchors: list[dict] | None = None,
    preview: bool = False,
) -> Path:
    suffix = ".build.preview.json" if preview else ".build.json"
    metadata_path = OUT_DIR / f"{angle_id}{suffix}"
    metadata_path.write_text(json.dumps({
        "angle_id": angle_id,
        "plan_id": plan.get("plan_id") if plan else None,
        "selected_visual_angle_variant_ids": plan.get("selected_visual_angle_variant_ids", []) if plan else [],
        "artcraft_return": artcraft_return or {},
        "used_image_anchor": str(portrait_path) if use_image_anchor else None,
        "shot_anchor_map": shot_anchors or [],
        "merged_prompts": merged_prompts,
    }, indent=2, ensure_ascii=False))
    return metadata_path

def build_one(angle: dict, no_voice: bool = False, dry_run: bool = False,
              plan: dict | None = None, artcraft_return: dict | None = None) -> dict:
    angle_id = angle["angle_id"]
    work = OUT_DIR / angle_id / "tmp"
    work.mkdir(parents=True, exist_ok=True)
    final_path = OUT_DIR / f"{angle_id}.mp4"
    context = build_generation_context(plan, artcraft_return)

    trace_id = new_trace_id("5_production")
    log_event(
        "5_production",
        "build_start",
        trace_id=trace_id,
        angle_id=angle_id,
        dry_run=dry_run,
        plan_id=plan.get("plan_id") if plan else None,
        artcraft_return=bool(artcraft_return),
    )

    print(f"\n=== Building {angle_id} ===")
    print(f"  Big idea: {angle.get('big_idea', '')}")
    print(f"  Hook:     {angle.get('hook', '')}")
    if plan:
        print(f"  Approved plan: {plan.get('plan_id')}")

    # 1. Veo clips per shot
    shot_prompts = angle.get("shot_prompts", [])
    clip_paths = []
    total_cost_estimate = 0.0
    # CHARACTER CONSISTENCY: collapse to FEWER, LONGER shots (2 × 8s = 16s, trim to 15s)
    # AND pass the same protagonist portrait to Veo's image-to-video for every shot.
    # This is the main fix for the "different woman in every clip" character drift problem.
    portrait_path = ROOT / "data" / "protagonist_portraits" / "aanya-28-mumbai.png"
    use_image_anchor = portrait_path.exists()
    if context["frame_paths"]:
        use_image_anchor = True
        portrait_path = Path(context["frame_paths"][0])
        print(f"  Using ArtCraft return frame as image anchor: {portrait_path}")
    if not use_image_anchor:
        print(f"  [warn] no portrait at {portrait_path} — falling back to text-to-video (will drift)")

    # Merge 4-shot list into 2 longer shots: combine shots 1+2 into shot A (hook+turn),
    # and shots 3+4 into shot B (reveal+landing). Each gets one 8s Veo clip.
    if len(shot_prompts) >= 4:
        merged_prompts = [
            {"t_start": 0, "t_end": 8,
             "shot": f"{enrich_shot_prompt(shot_prompts[0], context, 0)} Then: {enrich_shot_prompt(shot_prompts[1], context, 1)[:180]}"},
            {"t_start": 8, "t_end": 15,
             "shot": f"{enrich_shot_prompt(shot_prompts[2], context, 2)} Then: {enrich_shot_prompt(shot_prompts[3], context, 3)[:180]}"},
        ]
    elif len(shot_prompts) >= 2:
        merged_prompts = [{"t_start": 0, "t_end": 8, "shot": enrich_shot_prompt(shot_prompts[0], context, 0)},
                          {"t_start": 8, "t_end": 15, "shot": enrich_shot_prompt(shot_prompts[1], context, 1)}]
    else:
        merged_prompts = [
            {**sp, "shot": enrich_shot_prompt(sp, context, idx)}
            for idx, sp in enumerate(shot_prompts)
        ]

    failures = []
    shot_anchor_map = []
    for i, sp in enumerate(merged_prompts):
        # Veo 2 supports 5-8s. Use 8s (max) for both shots → richer single takes
        dur = 8
        clip_out = work / f"clip_{i+1}.mp4"
        prompt = sp.get("shot", "")
        shot_anchor = resolve_shot_anchor(sp, context)
        active_anchor_path = portrait_path
        shot_uses_image_anchor = use_image_anchor
        # Anchor every prompt with "the woman shown in the reference image"
        if shot_uses_image_anchor:
            prompt = f"The exact same Indian woman shown in the reference image. {prompt}"
        if shot_anchor:
            active_anchor_path = Path(shot_anchor)
            shot_uses_image_anchor = True
        shot_anchor_map.append({
            "shot_idx": i,
            "t_start": sp.get("t_start"),
            "t_end": sp.get("t_end"),
            "anchor_path": str(active_anchor_path) if shot_uses_image_anchor else None,
            "anchor_source": "artcraft-beat" if shot_anchor else ("artcraft-global" if context.get("frame_paths") else "portrait-default" if use_image_anchor else "text-only"),
        })
        print(f"  [{i+1}/{len(merged_prompts)}] {dur}s clip ({'image-anchored' if shot_uses_image_anchor else 'text-only'}): {prompt[:80]}")
        if dry_run:
            print(f"    DRY RUN — would call Veo image-to-video duration={dur}s")
            continue
        with timed("layer4.veo_clip", trace_id=trace_id, shot_idx=i, duration=dur) as ev:
            res = generate_video(
                prompt=prompt, out_path=str(clip_out),
                duration_seconds=dur, aspect_ratio="9:16",
                image_path=str(active_anchor_path) if shot_uses_image_anchor else None,
            )
            if not res.get("ok"):
                ev.set(success=False, error=res.get("error"))
                err = res.get("error", "unknown")
                print(f"    FAILED: {err} — skipping this shot")
                failures.append({"shot_idx": i, "error": str(err)[:200]})
                continue
            ev.set(success=True, size_bytes=res.get("size_bytes"))
        clip_paths.append(str(clip_out))
        total_cost_estimate += dur * 0.10

    if not clip_paths and not dry_run:
        print(f"\n❌ ALL shots failed: {failures}")
        return {"ok": False, "angle_id": angle_id, "all_failed": True, "failures": failures}
    if failures:
        print(f"\n⚠ {len(failures)}/{len(shot_prompts)} shots failed — proceeding with {len(clip_paths)} successful")

    if dry_run:
        metadata_path = write_build_metadata(
            angle_id=angle_id,
            merged_prompts=merged_prompts,
            portrait_path=portrait_path,
            use_image_anchor=use_image_anchor,
            plan=plan,
            artcraft_return=artcraft_return,
            shot_anchors=shot_anchor_map,
            preview=True,
        )
        return {"ok": True, "dry_run": True, "angle_id": angle_id,
                "n_shots": len(shot_prompts),
                "estimated_cost_usd": round(sum(max(2, sp.get('t_end', 0) - sp.get('t_start', 0)) * 0.10
                                                for sp in shot_prompts), 2),
                "preview_metadata_path": str(metadata_path)}

    # 2. Stitch clips
    stitched = work / "stitched.mp4"
    print("  Stitching ...")
    stitch_clips(clip_paths, str(stitched))

    current = stitched

    # 3. Voiceover (optional)
    if not no_voice and angle.get("voiceover_script"):
        print("  Generating voiceover ...")
        vo_path = work / "voice.mp3"
        try:
            make_voiceover(angle["voiceover_script"], str(vo_path))
            with_voice = work / "with_voice.mp4"
            add_audio_track(str(current), str(vo_path), str(with_voice))
            current = with_voice
        except Exception as e:
            print(f"  voiceover failed (continuing without): {e}")

    # 4. Burn text overlays
    if angle.get("text_overlays"):
        print("  Burning text overlays ...")
        with_text = work / "with_text.mp4"
        burn_text_overlays(str(current), angle["text_overlays"], str(with_text))
        current = with_text

    # 5. Move to final path
    shutil.copy(current, final_path)
    metadata_path = write_build_metadata(
        angle_id=angle_id,
        merged_prompts=merged_prompts,
        portrait_path=portrait_path,
        use_image_anchor=use_image_anchor,
        plan=plan,
        artcraft_return=artcraft_return,
        shot_anchors=shot_anchor_map,
        preview=False,
    )
    log_event("5_production", "build_complete", trace_id=trace_id, angle_id=angle_id,
              estimated_cost_usd=round(total_cost_estimate, 2),
              size_bytes=final_path.stat().st_size)

    print(f"\n✅ Built {final_path} ({final_path.stat().st_size / 1024:.1f} KB)")
    print(f"   Estimated Veo cost: ~${total_cost_estimate:.2f}")
    return {"ok": True, "angle_id": angle_id, "out_path": str(final_path),
            "estimated_cost_usd": round(total_cost_estimate, 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--angle-id", help="specific angle to build (else first)")
    ap.add_argument("--plan-id", help="approved plan to build from")
    ap.add_argument("--no-voice", action="store_true", help="skip voiceover")
    ap.add_argument("--dry-run", action="store_true", help="plan only, no Veo calls")
    args = ap.parse_args()

    if not have("ffmpeg"):
        sys.exit("ffmpeg not on PATH. Install: brew install ffmpeg")

    angles = load_execution_variants()
    if not angles:
        sys.exit("execution_variants.json is empty.")

    plan = get_plan(plan_id=args.plan_id, execution_id=args.angle_id)
    artcraft_return = load_artcraft_return(plan)

    if args.plan_id and plan:
        match = [a for a in angles if a.get("angle_id") == plan.get("execution_variant_id")]
        if not match:
            sys.exit(f"execution {plan.get('execution_variant_id')} from plan {args.plan_id} not found in execution_variants.json")
        angle = match[0]
    elif args.angle_id:
        match = [a for a in angles if a.get("angle_id") == args.angle_id]
        if not match:
            sys.exit(f"angle_id {args.angle_id} not found in execution_variants.json")
        angle = match[0]
    else:
        angle = angles[0]

    plan_blockers = validate_plan(angle, plan if args.plan_id else None, load_visual_angle_variants())
    if plan_blockers:
        if args.dry_run:
            print("Plan validation warnings during dry run:")
            for blocker in plan_blockers:
                print(f"  - {blocker}")
        else:
            sys.exit("approved plan validation failed:\n- " + "\n- ".join(plan_blockers))
    if args.plan_id and not args.dry_run and not artcraft_return:
        sys.exit(f"approved plan {args.plan_id} has no ArtCraft return yet")

    result = build_one(
        angle,
        no_voice=args.no_voice,
        dry_run=args.dry_run,
        plan=plan if args.plan_id else None,
        artcraft_return=artcraft_return if args.plan_id else None,
    )
    print("\n" + json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
