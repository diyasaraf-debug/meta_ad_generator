"""
End-to-end smoke test of Layer 3 → Layer 3.5 chain on one angle.

Steps:
  1. Read data/angles.json, pick the first angle
  2. Generate 4 placeholder storyboard images (PIL — text on coloured panels)
     — simulates what SDXL would produce
  3. Stitch into 15s mp4 via storyboard_to_video
  4. Run TRIBE → 7-dim neuromarketing profile
  5. Print summary

Run with TRIBE venv:
  /Users/diyasaraf/tribev2/venv/bin/python3 layer3_5/test_e2e.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(Path(__file__).parent))


def make_placeholder_panel(text: str, out_path: str, color: tuple = (180, 140, 120)) -> None:
    """Create a 1280x720 panel with text on coloured background — proxy for an SDXL frame."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (1280, 720), color=color)
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 32)
    except Exception:
        font = ImageFont.load_default()
    # word-wrap at ~40 chars
    words = text.split()
    lines, cur = [], ""
    for w in words:
        if len(cur + " " + w) <= 40:
            cur = (cur + " " + w).strip()
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    y = 200
    for ln in lines[:8]:
        draw.text((80, y), ln, font=font, fill=(255, 255, 255))
        y += 50
    img.save(out_path)


def main():
    angles = json.loads((ROOT / "data" / "angles.json").read_text())
    if not angles:
        sys.exit("No angles in data/angles.json")
    angle = angles[0]
    print(f"Test angle: {angle.get('angle_id', '?')}")
    print(f"  Hook:    {angle.get('hook', '')}")
    print(f"  Visual:  {angle.get('visual_brief', '')}")
    print(f"  Arc:     {angle.get('emotion_arc', '')}\n")

    # 1. Storyboard placeholders
    sb_dir = ROOT / "data" / "storyboards" / angle["angle_id"]
    sb_dir.mkdir(parents=True, exist_ok=True)

    panels = [
        ("HOOK", angle.get("hook", ""), (200, 130, 110)),
        ("PROBLEM", angle.get("anchored_sub_pain", "")[:120], (130, 100, 100)),
        ("SOLUTION", angle.get("matched_product", ""), (140, 170, 130)),
        ("CTA", "Try " + str(angle.get("matched_product", ""))[:50], (180, 160, 110)),
    ]
    img_paths = []
    for i, (label, text, color) in enumerate(panels):
        p = str(sb_dir / f"panel_{i+1}_{label}.png")
        make_placeholder_panel(f"{label}\n{text}", p, color)
        img_paths.append(p)
        print(f"  → storyboard panel {i+1}: {p}")

    # 2. Storyboard → 15s mp4
    print("\n[2] storyboard → 15s mp4 ...")
    from storyboard_to_video import storyboard_to_video
    video_path = str(ROOT / "data" / "test_clips" / f"{angle['angle_id']}.mp4")
    Path(video_path).parent.mkdir(parents=True, exist_ok=True)
    storyboard_to_video(img_paths, video_path)
    print(f"  → {video_path}")

    # 3. TRIBE 7-dim profile
    print("\n[3] TRIBE → 7-dim profile ...")
    from tribe_scorer import score
    from neuromarketing_profile import IndiaContext

    ctx = IndiaContext(
        platform="reels",
        language="hindi_english_mix",
        has_music=True,
        has_voiceover=False,    # placeholder video has no voice
        has_celebrity=False,
        has_real_person_ugc=False,  # placeholders, not real talent
    )
    profile = score(video_path, ctx=ctx)

    out_path = ROOT / "data" / f"e2e_profile_{angle['angle_id']}.json"
    out_path.write_text(json.dumps(profile, indent=2, default=float, ensure_ascii=False))

    print("\n" + "=" * 70)
    print(f"E2E PROFILE — {angle['angle_id']}")
    print("=" * 70)
    for dim in ["attention_capture", "memory_encoding", "cognitive_fluency",
                "behavioral_intent", "contextual_fit"]:
        c = profile[dim].get("composite", "-")
        print(f"  {dim:22s} composite = {c:.4f}" if isinstance(c, float) else f"  {dim:22s} {c}")
    em = profile["emotional_response"]
    print(f"  emotional_response     valence={em['valence']:.3f} arousal={em['arousal']:.3f}")
    print(f"  diagnostic_flags: {len(profile['diagnostic_flags'])}")
    for f in profile["diagnostic_flags"]:
        print(f"    LOW {f['low']}: {f['fix']}")
    print(f"\nProfile JSON saved → {out_path}")


if __name__ == "__main__":
    main()
