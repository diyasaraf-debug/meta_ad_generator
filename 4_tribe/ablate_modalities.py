"""
Generate modality-ablated versions of a video for TRIBE attribution.

Given an input mp4, produces N variants where one modality is suppressed:

  • <stem>_full.mp4              — pristine copy (control)
  • <stem>_no_audio.mp4          — audio track removed (silent)
  • <stem>_no_voice.mp4          — voiceover EQ'd out, music kept
                                    (high-pass + ducking on the speech band)
  • <stem>_no_music.mp4          — music attenuated, voice kept
                                    (band-stop on common synth-pad band)
  • <stem>_no_video.mp4          — first frame frozen for the whole duration
                                    (audio kept, motion gone)
  • <stem>_blurred.mp4           — heavy gaussian blur on video (gist gone)

After scoring all 6 through TRIBE, the per-dimension delta from `_full`
attributes that dimension to the suppressed modality:
  e.g. attention drops 40% in `_no_voice` but only 5% in `_no_music`
  → attention is voice-driven for this ad.

NOTE: voice/music separation by EQ alone is approximate. A clean separation
would need a vocal-isolation model (e.g. demucs); for first-pass attribution
the EQ approach is sufficient and cheap.

Usage:
  venv/bin/python3 4_tribe/ablate_modalities.py path/to/video.mp4 \
      --out-dir data/ablations/<stem>/

Then score all 6 outputs through TRIBE batch.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ABLATIONS = ["full", "no_audio", "no_voice", "no_music", "no_video", "blurred"]


def have_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def run(cmd: list[str]) -> None:
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        sys.stderr.write(f"FAILED: {' '.join(cmd)}\n{res.stderr[:600]}\n")
        raise SystemExit(res.returncode)


def ablate_full(src: Path, dst: Path) -> None:
    run(["ffmpeg", "-y", "-i", str(src), "-c", "copy", str(dst)])


def ablate_no_audio(src: Path, dst: Path) -> None:
    run(["ffmpeg", "-y", "-i", str(src), "-c:v", "copy", "-an", str(dst)])


def ablate_no_voice(src: Path, dst: Path) -> None:
    """High-pass filter at 350 Hz drops most male speech fundamentals; bandstop
    at 200-3500 Hz further attenuates speech formants. Music outside that band
    survives roughly intact."""
    run([
        "ffmpeg", "-y", "-i", str(src),
        "-c:v", "copy",
        "-af", "highpass=f=350,bandreject=f=1000:width_type=h:w=2000",
        str(dst),
    ])


def ablate_no_music(src: Path, dst: Path) -> None:
    """Bandpass voice band 250-3500 Hz; everything outside (sub-bass, hi-hats,
    synth pads) is heavily attenuated. Voice survives, music is gutted."""
    run([
        "ffmpeg", "-y", "-i", str(src),
        "-c:v", "copy",
        "-af", "bandpass=f=1500:width_type=h:w=2500",
        str(dst),
    ])


def ablate_no_video(src: Path, dst: Path) -> None:
    """Hold the first frame for the full duration; audio passes through.
    Tests whether motion is carrying the predicted signal."""
    # Probe duration
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(src)],
        capture_output=True, text=True,
    )
    duration = float(probe.stdout.strip() or "10")
    # Extract first frame to PNG, then loop it back to a video at original duration
    frame = dst.parent / f"{src.stem}_frame0.png"
    run(["ffmpeg", "-y", "-i", str(src), "-vframes", "1", str(frame)])
    run([
        "ffmpeg", "-y",
        "-loop", "1", "-i", str(frame),
        "-i", str(src),
        "-map", "0:v", "-map", "1:a?",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-t", f"{duration:.2f}",
        "-shortest",
        str(dst),
    ])
    frame.unlink(missing_ok=True)


def ablate_blurred(src: Path, dst: Path) -> None:
    """Heavy gaussian blur erases gist (face, framing) but keeps coarse
    luminance + motion energy. Tests whether the model is using detail."""
    run([
        "ffmpeg", "-y", "-i", str(src),
        "-vf", "gblur=sigma=15",
        "-c:a", "copy",
        str(dst),
    ])


ABLATION_FUNCS = {
    "full":     ablate_full,
    "no_audio": ablate_no_audio,
    "no_voice": ablate_no_voice,
    "no_music": ablate_no_music,
    "no_video": ablate_no_video,
    "blurred":  ablate_blurred,
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", help="Input mp4 path")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--only", nargs="+", choices=ABLATIONS,
                    help="Only produce these ablations (default: all 6)")
    args = ap.parse_args()

    if not have_ffmpeg():
        raise SystemExit("ffmpeg not on PATH")

    src = Path(args.video).resolve()
    if not src.exists():
        raise SystemExit(f"Input not found: {src}")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    targets = args.only or ABLATIONS
    print(f"Ablating {src.name} → {len(targets)} variants in {out_dir}/")
    for ablation in targets:
        dst = out_dir / f"{src.stem}_{ablation}.mp4"
        if dst.exists():
            print(f"  [skip] {dst.name} (exists)")
            continue
        print(f"  → {ablation}")
        ABLATION_FUNCS[ablation](src, dst)
    print("\n✅ Done. Score these through TRIBE then run compare_distributions.py")


if __name__ == "__main__":
    main()
