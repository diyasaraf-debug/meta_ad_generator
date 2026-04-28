"""
Layer 3.5: TRIBE v2 Neural Scoring

Wraps Meta's TRIBE v2 fMRI prediction model to score ad video clips.
TRIBE outputs (T, 20484) z-scored BOLD predictions on fsaverage5 cortical mesh
at TR=1.0s. We collapse to a scalar via ROI mask + temporal mean.

IMPORTANT — what this module does NOT do:
1. Predict CTR or business outcomes. TRIBE predicts neural activity. Mapping
   neural activity → ad performance requires a calibration corpus + downstream
   linear probe trained on labeled ads. Until then, scores are DIRECTIONAL ONLY.
2. Score static images directly. TRIBE expects temporal stimuli; static images
   produce flat low-variance predictions. Use storyboard_to_video.py to wrap
   storyboards into 15s clips first.

Run from the TRIBE venv:
    /Users/diyasaraf/tribev2/venv/bin/python3 layer3_5/tribe_scorer.py <video.mp4>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

EXPECTED_VERTICES = 20484  # fsaverage5 mesh, per Meta docs
EXPECTED_TR = 1.0          # seconds per segment


def load_model(cache_folder: str = "./cache", device: str = "auto"):
    """Load TRIBE v2 from HuggingFace. Falls back to CPU on Mac (MPS not officially supported)."""
    import torch
    from tribev2 import TribeModel

    if device == "auto":
        if torch.cuda.is_available():
            device = "cuda"
        elif torch.backends.mps.is_available():
            # MPS works for many ops but TRIBE has surface-mesh ops that may not be MPS-optimized.
            # Documented: official setup expects A100 GPU (40GB). MPS will be slow.
            print("[warn] No CUDA. Falling back to MPS — expect slow inference. Use cloud GPU for production.")
            device = "mps"
        else:
            print("[warn] No GPU. Falling back to CPU — expect very slow inference.")
            device = "cpu"

    Path(cache_folder).mkdir(parents=True, exist_ok=True)
    print(f"Loading TribeModel from facebook/tribev2 → device={device}")
    model = TribeModel.from_pretrained(
        "facebook/tribev2",
        cache_folder=cache_folder,
        device=device,
    )
    return model


def score_video(
    model,
    video_path: str,
    roi_vertices: np.ndarray | None = None,
) -> dict:
    """Run TRIBE inference on a video clip.

    Returns:
        {
          "video_path": str,
          "preds_shape": [T, n_vertices],
          "tr_seconds": float (assumed 1.0),
          "scalar_score": float | None  (None if no ROI mask),
          "roi_size": int | None,
          "raw_preds_path": str  (npy file with full (T, n_vertices) tensor),
          "warnings": [str],
        }
    """
    warnings: list[str] = []
    video_path = str(Path(video_path).expanduser().resolve())

    print(f"  Building events from {video_path} ...")
    events = model.get_events_dataframe(video_path=video_path)

    print("  Running predict() ...")
    preds, segments = model.predict(events=events, verbose=True)
    T, n_vertices = preds.shape

    if n_vertices != EXPECTED_VERTICES:
        warnings.append(
            f"Vertex count {n_vertices} != expected {EXPECTED_VERTICES} — "
            "likely a different fsaverage resolution or ROI-pre-masked output."
        )

    # Save raw tensor — caller decides what to do with it
    raw_dir = Path(__file__).parent.parent / "data" / "tribe_predictions"
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / f"{Path(video_path).stem}.npy"
    np.save(raw_path, preds)

    # Collapse to scalar if ROI provided
    scalar_score = None
    if roi_vertices is not None:
        roi_vertices = np.asarray(roi_vertices, dtype=int)
        if roi_vertices.max() >= n_vertices:
            warnings.append(
                f"ROI max index {roi_vertices.max()} >= vertex count {n_vertices} — clipping."
            )
            roi_vertices = roi_vertices[roi_vertices < n_vertices]
        roi_activity = preds[:, roi_vertices]                # (T, n_roi)
        scalar_score = float(roi_activity.mean())            # mean over time + ROI
        warnings.append(
            "Scalar is raw z-scored mean. NOT calibrated — directional only "
            "until a reference corpus + isotonic regression is fit."
        )
    else:
        warnings.append(
            "No ROI mask provided — only raw (T, n_vertices) predictions saved. "
            "Provide --roi <indices.npy> or pass roi_vertices=... to get a scalar."
        )

    return {
        "video_path": video_path,
        "preds_shape": [int(T), int(n_vertices)],
        "tr_seconds": EXPECTED_TR,
        "scalar_score": scalar_score,
        "roi_size": int(len(roi_vertices)) if roi_vertices is not None else None,
        "raw_preds_path": str(raw_path),
        "warnings": warnings,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", help="path to a 15s mp4 ad clip")
    ap.add_argument("--roi", help="path to .npy file with ROI vertex indices", default=None)
    ap.add_argument("--cache", default="./cache", help="HF cache folder for model weights")
    ap.add_argument("--device", default="auto", help="auto, cuda, mps, cpu")
    args = ap.parse_args()

    model = load_model(cache_folder=args.cache, device=args.device)

    roi = np.load(args.roi) if args.roi else None
    result = score_video(model, args.video, roi_vertices=roi)

    print("\n" + json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
