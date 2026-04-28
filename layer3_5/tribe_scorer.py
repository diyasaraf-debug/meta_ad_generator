"""
Layer 3.5: TRIBE v2 → 7-dimensional neuromarketing profile (India-aware).

Pipeline:
  1. Load TRIBE v2 weights from facebook/tribev2 on HuggingFace
  2. Build events from a 15s mp4 ad clip
  3. Run predict() → (T, 20484) z-scored BOLD predictions
  4. Apply ROI masks (built once via roi_masks.py)
  5. Produce 7-dim profile via neuromarketing_profile.build_profile()

The output is a diagnostic of the predicted user journey (attention →
emotion → memory → fluency → intent), NOT a single calibrated CTR estimate.
Calibration to business outcomes requires a labeled reference corpus
(see DIAGNOSTIC_PLAYBOOK in neuromarketing_profile.py).

Run with TRIBE venv:
    /Users/diyasaraf/tribev2/venv/bin/python3 layer3_5/tribe_scorer.py <video.mp4>
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Optional

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))
from neuromarketing_profile import (  # noqa: E402
    IndiaContext,
    REQUIRED_ROIS,
    build_profile,
)
from common.tracing import log_event, new_trace_id, timed  # noqa: E402

EXPECTED_VERTICES = 20484
EXPECTED_TR = 1.0
DEFAULT_ROI_PATH = Path(__file__).parent.parent / "data" / "roi_mask_fsaverage5.npz"


def load_model(cache_folder: str = "./cache", device: str = "auto"):
    import torch
    from tribev2 import TribeModel

    if device == "auto":
        if torch.cuda.is_available():
            device = "cuda"
        elif torch.backends.mps.is_available():
            print("[warn] No CUDA — MPS fallback. Slow. Use cloud GPU for production.")
            device = "mps"
        else:
            print("[warn] No GPU — CPU fallback. Very slow.")
            device = "cpu"
    Path(cache_folder).mkdir(parents=True, exist_ok=True)
    print(f"Loading TribeModel from facebook/tribev2 → device={device}")
    return TribeModel.from_pretrained(
        "facebook/tribev2",
        cache_folder=cache_folder,
        device=device,
    )


def load_roi(path: Path = DEFAULT_ROI_PATH) -> dict:
    if not path.exists():
        sys.exit(
            f"ROI mask not found at {path}.\n"
            f"Build it once: /Users/diyasaraf/tribev2/venv/bin/python3 layer3_5/roi_masks.py"
        )
    f = np.load(path)
    roi = {k: f[k] for k in f.files}
    missing = REQUIRED_ROIS - set(roi.keys())
    if missing:
        sys.exit(f"ROI file is missing required regions: {sorted(missing)}")
    return roi


def score(
    video_path: str,
    cache_folder: str = "./cache",
    device: str = "auto",
    ctx: Optional[IndiaContext] = None,
    save_raw: bool = True,
    trace_id: Optional[str] = None,
) -> dict:
    if trace_id is None:
        trace_id = new_trace_id("layer3_5")
    log_event("layer3_5", "score_start", trace_id=trace_id, video_path=str(video_path))

    with timed("layer3_5.load_model", trace_id=trace_id, device=device):
        model = load_model(cache_folder=cache_folder, device=device)
    with timed("layer3_5.load_roi", trace_id=trace_id):
        roi = load_roi()

    print(f"  Building events from {video_path} ...")
    with timed("layer3_5.get_events", trace_id=trace_id):
        events = model.get_events_dataframe(video_path=str(Path(video_path).resolve()))

    print("  Running predict() ...")
    with timed("layer3_5.predict", trace_id=trace_id, video=Path(video_path).name) as ev:
        preds, _segments = model.predict(events=events, verbose=True)
        T, n_vertices = preds.shape
        ev.set(T=int(T), n_vertices=int(n_vertices))
    print(f"  preds shape: {preds.shape}  (TR={EXPECTED_TR}s)")

    if n_vertices != EXPECTED_VERTICES:
        print(f"[warn] Vertex count {n_vertices} != expected {EXPECTED_VERTICES}")
        log_event("layer3_5", "vertex_count_mismatch", trace_id=trace_id,
                  expected=EXPECTED_VERTICES, got=int(n_vertices))

    if save_raw:
        raw_dir = Path(__file__).parent.parent / "data" / "tribe_predictions"
        raw_dir.mkdir(parents=True, exist_ok=True)
        raw_path = raw_dir / f"{Path(video_path).stem}.npy"
        np.save(raw_path, preds)
        print(f"  Raw preds saved → {raw_path}")

    with timed("layer3_5.build_profile", trace_id=trace_id):
        profile = build_profile(preds, roi, ctx=ctx)
    profile["video_path"] = str(Path(video_path).resolve())
    profile["preds_shape"] = list(preds.shape)
    profile["tr_seconds"] = EXPECTED_TR
    profile["trace_id"] = trace_id
    log_event("layer3_5", "score_complete", trace_id=trace_id,
              n_diagnostic_flags=len(profile.get("diagnostic_flags", [])))
    return profile


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", help="path to a 15s mp4 ad clip")
    ap.add_argument("--cache", default="./cache")
    ap.add_argument("--device", default="auto")
    ap.add_argument("--out", default=None, help="path to write profile JSON")
    # India context flags
    ap.add_argument("--platform", default="reels")
    ap.add_argument("--language", default="hindi_english_mix")
    ap.add_argument("--no-music", action="store_true")
    ap.add_argument("--no-voiceover", action="store_true")
    ap.add_argument("--celebrity", action="store_true")
    ap.add_argument("--festive", action="store_true")
    args = ap.parse_args()

    ctx = IndiaContext(
        platform=args.platform,
        language=args.language,
        has_music=not args.no_music,
        has_voiceover=not args.no_voiceover,
        has_celebrity=args.celebrity,
        festive_context=args.festive,
    )

    profile = score(args.video, cache_folder=args.cache, device=args.device, ctx=ctx)

    out_str = json.dumps(profile, indent=2, default=float)
    print(out_str)

    if args.out:
        Path(args.out).write_text(out_str)
        print(f"\nProfile saved → {args.out}")


if __name__ == "__main__":
    main()
