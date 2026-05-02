"""
Storyboard → Video (Ken Burns + crossfades) for TRIBE pre-scoring.

TRIBE expects temporal stimuli; static images produce habituated flat predictions.
This utility wraps 4 storyboard images into a ~15s mp4 with:
  - Ken Burns effect per panel (slow zoom + pan)
  - 0.5s crossfades between panels
  - Optional voiceover track (gTTS or user-provided audio)

Uses ffmpeg directly — no Python deps beyond stdlib + ffmpeg binary on PATH.

Run with the project venv:
    venv/bin/python3 layer3_5/storyboard_to_video.py img1.png img2.png img3.png img4.png \
      --out clip.mp4 [--audio voice.mp3]
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path


PER_SCENE_SEC = 3.5     # 4 scenes × 3.5s = 14s + 1s for fades = 15s
CROSSFADE_SEC = 0.5
FPS = 24
RESOLUTION = (1280, 720)


def have_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def ken_burns_clip(image: str, out: str, duration: float = PER_SCENE_SEC) -> None:
    """Slow zoom-in pan over a single image, output as silent mp4."""
    w, h = RESOLUTION
    total_frames = int(duration * FPS)
    # zoompan: slow zoom from 1.0 to 1.15, with slight horizontal pan
    cmd = [
        "ffmpeg", "-y", "-loop", "1", "-i", image,
        "-vf", (
            f"scale={w*2}:{h*2},"
            f"zoompan=z='min(zoom+0.0008,1.15)':"
            f"x='iw/2-(iw/zoom/2)+sin(on/{total_frames}*PI)*100':"
            f"y='ih/2-(ih/zoom/2)':"
            f"d={total_frames}:s={w}x{h}:fps={FPS}"
        ),
        "-t", str(duration),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an",
        out,
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def stitch_with_crossfades(panel_clips: list[str], out: str, fade: float = CROSSFADE_SEC) -> None:
    """Concat panel clips with overlapping crossfades."""
    # Build complex xfade filter chain
    inputs = []
    for c in panel_clips:
        inputs.extend(["-i", c])

    # Build chained xfade filters
    n = len(panel_clips)
    if n == 1:
        shutil.copy(panel_clips[0], out)
        return

    filter_parts = []
    cur = "[0:v]"
    cur_dur = PER_SCENE_SEC
    for i in range(1, n):
        offset = cur_dur - fade
        next_label = f"v{i}"
        filter_parts.append(
            f"{cur}[{i}:v]xfade=transition=fade:duration={fade}:offset={offset}[{next_label}]"
        )
        cur = f"[{next_label}]"
        cur_dur = cur_dur + PER_SCENE_SEC - fade

    filter_complex = ";".join(filter_parts)
    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", filter_complex,
        "-map", cur,
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        out,
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def add_audio(video_path: str, audio_path: str, out: str) -> None:
    cmd = [
        "ffmpeg", "-y", "-i", video_path, "-i", audio_path,
        "-c:v", "copy", "-c:a", "aac", "-shortest",
        out,
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def storyboard_to_video(
    images: list[str],
    out_path: str,
    audio_path: str | None = None,
) -> str:
    if not have_ffmpeg():
        sys.exit("ffmpeg not on PATH — install via `brew install ffmpeg`")
    if len(images) < 1:
        sys.exit("Need at least 1 storyboard image")

    work = Path(out_path).parent
    work.mkdir(parents=True, exist_ok=True)
    panel_clips = []
    for i, img in enumerate(images):
        panel_path = str(work / f"_panel_{i}.mp4")
        print(f"  [{i+1}/{len(images)}] Ken Burns on {img}")
        ken_burns_clip(img, panel_path)
        panel_clips.append(panel_path)

    silent_out = str(work / "_silent.mp4") if audio_path else out_path
    print(f"  Stitching {len(panel_clips)} panels with {CROSSFADE_SEC}s crossfades ...")
    stitch_with_crossfades(panel_clips, silent_out)

    if audio_path:
        print(f"  Adding audio track {audio_path} ...")
        add_audio(silent_out, audio_path, out_path)
        Path(silent_out).unlink(missing_ok=True)

    for p in panel_clips:
        Path(p).unlink(missing_ok=True)
    print(f"  Saved → {out_path}")
    return out_path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("images", nargs="+", help="storyboard image paths in order")
    ap.add_argument("--out", required=True, help="output mp4 path")
    ap.add_argument("--audio", default=None, help="optional voice/music audio file")
    args = ap.parse_args()
    storyboard_to_video(args.images, args.out, args.audio)


if __name__ == "__main__":
    main()
