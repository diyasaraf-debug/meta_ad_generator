"""
Layer 4: Build a finished 15s ad from one angle.

Pipeline:
  1. Read data/angles.json, pick an angle by --angle-id (or first one)
  2. For each shot_prompt (4 beats): call Veo → save clip
  3. Stitch the 4 clips with FFmpeg
  4. Generate voiceover from voiceover_script via gTTS
  5. Mix voiceover + video
  6. Burn text_overlays as drawtext filters
  7. Save final mp4 to data/generated_ads/<angle_id>.mp4

Run:
  venv/bin/python3 layer4/build_ad.py                       # first angle
  venv/bin/python3 layer4/build_ad.py --angle-id ang-acne-confession
  venv/bin/python3 layer4/build_ad.py --no-voice            # skip voiceover
  venv/bin/python3 layer4/build_ad.py --dry-run             # plan, don't call Veo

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
ANGLES_PATH = ROOT / "data" / "angles.json"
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


def make_voiceover(voiceover_script: list[dict], out_path: str, lang: str = "en") -> str:
    """Concat per-line gTTS clips into one mp3 timed roughly to script."""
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


def add_audio_track(video_in: str, audio_in: str, out: str) -> None:
    """Mux audio onto video, trim to shorter."""
    run(["ffmpeg", "-y", "-i", video_in, "-i", audio_in,
         "-c:v", "copy", "-c:a", "aac", "-shortest", out])


def burn_text_overlays(video_in: str, overlays: list[dict], out: str) -> None:
    """Burn each overlay as a drawtext filter."""
    if not overlays:
        shutil.copy(video_in, out)
        return
    filters = []
    for ov in overlays:
        text = ov.get("text", "").replace("'", r"\'").replace(":", r"\:")
        if not text:
            continue
        t0, t1 = ov.get("t_start", 0), ov.get("t_end", 3)
        filters.append(
            f"drawtext=text='{text}':"
            f"fontcolor=white:fontsize=64:bordercolor=black:borderw=3:"
            f"x=(w-text_w)/2:y=h-text_h-80:"
            f"enable='between(t,{t0},{t1})'"
        )
    if not filters:
        shutil.copy(video_in, out)
        return
    run(["ffmpeg", "-y", "-i", video_in, "-vf", ",".join(filters),
         "-c:a", "copy", out])


# ── Main ──────────────────────────────────────────────────────────────────────

def build_one(angle: dict, no_voice: bool = False, dry_run: bool = False) -> dict:
    angle_id = angle["angle_id"]
    work = OUT_DIR / angle_id / "tmp"
    work.mkdir(parents=True, exist_ok=True)
    final_path = OUT_DIR / f"{angle_id}.mp4"

    trace_id = new_trace_id("layer4")
    log_event("layer4", "build_start", trace_id=trace_id, angle_id=angle_id, dry_run=dry_run)

    print(f"\n=== Building {angle_id} ===")
    print(f"  Big idea: {angle.get('big_idea', '')}")
    print(f"  Hook:     {angle.get('hook', '')}")

    # 1. Veo clips per shot
    shot_prompts = angle.get("shot_prompts", [])
    clip_paths = []
    total_cost_estimate = 0.0
    for i, sp in enumerate(shot_prompts):
        dur = max(2, sp.get("t_end", 0) - sp.get("t_start", 0))  # min 2s
        clip_out = work / f"clip_{i+1}.mp4"
        prompt = sp.get("shot", "")
        print(f"  [{i+1}/{len(shot_prompts)}] {dur}s clip: {prompt[:80]}")
        if dry_run:
            print(f"    DRY RUN — would call Veo with duration={dur}s")
            continue
        with timed("layer4.veo_clip", trace_id=trace_id, shot_idx=i, duration=dur) as ev:
            res = generate_video(prompt=prompt, out_path=str(clip_out),
                                 duration_seconds=dur, aspect_ratio="9:16")
            if not res.get("ok"):
                ev.set(success=False, error=res.get("error"))
                print(f"    FAILED: {res.get('error')}")
                return {"ok": False, "angle_id": angle_id, "error": res.get("error")}
            ev.set(success=True, size_bytes=res.get("size_bytes"))
        clip_paths.append(str(clip_out))
        # Per-second cost rough estimate (assumes Fast 720p)
        total_cost_estimate += dur * 0.10

    if dry_run:
        return {"ok": True, "dry_run": True, "angle_id": angle_id,
                "n_shots": len(shot_prompts),
                "estimated_cost_usd": round(sum(max(2, sp.get('t_end', 0) - sp.get('t_start', 0)) * 0.10
                                                for sp in shot_prompts), 2)}

    # 2. Stitch clips
    stitched = work / "stitched.mp4"
    print("  Stitching ...")
    stitch_clips(clip_paths, str(stitched))

    current = stitched

    # 3. Voiceover (optional)
    if not no_voice and angle.get("voiceover_script"):
        print("  Generating voiceover (gTTS) ...")
        vo_path = work / "voice.mp3"
        try:
            make_voiceover(angle["voiceover_script"], str(vo_path), lang="en")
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
    log_event("layer4", "build_complete", trace_id=trace_id, angle_id=angle_id,
              estimated_cost_usd=round(total_cost_estimate, 2),
              size_bytes=final_path.stat().st_size)

    print(f"\n✅ Built {final_path} ({final_path.stat().st_size / 1024:.1f} KB)")
    print(f"   Estimated Veo cost: ~${total_cost_estimate:.2f}")
    return {"ok": True, "angle_id": angle_id, "out_path": str(final_path),
            "estimated_cost_usd": round(total_cost_estimate, 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--angle-id", help="specific angle to build (else first)")
    ap.add_argument("--no-voice", action="store_true", help="skip voiceover")
    ap.add_argument("--dry-run", action="store_true", help="plan only, no Veo calls")
    args = ap.parse_args()

    if not have("ffmpeg"):
        sys.exit("ffmpeg not on PATH. Install: brew install ffmpeg")

    if not ANGLES_PATH.exists():
        sys.exit(f"{ANGLES_PATH} not found. Run Layer 3a + 3b first.")
    angles = json.loads(ANGLES_PATH.read_text())
    if not angles:
        sys.exit("angles.json is empty.")

    if args.angle_id:
        match = [a for a in angles if a.get("angle_id") == args.angle_id]
        if not match:
            sys.exit(f"angle_id {args.angle_id} not found in angles.json")
        angle = match[0]
    else:
        angle = angles[0]

    result = build_one(angle, no_voice=args.no_voice, dry_run=args.dry_run)
    print("\n" + json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
