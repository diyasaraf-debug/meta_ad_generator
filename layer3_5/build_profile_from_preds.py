"""
Build the 7-dim neuromarketing profile from a preds.npy downloaded from GCP/Kaggle.

Decouples expensive TRIBE inference (cloud GPU) from cheap profile assembly
(local CPU). Run locally after downloading preds.npy from the GPU VM.

Usage:
  venv/bin/python3 layer3_5/build_profile_from_preds.py \
      --preds data/tribe_predictions/ang-acne-stubborn-bumps/preds.npy \
      --out data/tribe_predictions/ang-acne-stubborn-bumps/profile.json
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from neuromarketing_profile import IndiaContext, build_profile, REQUIRED_ROIS  # noqa: E402

DEFAULT_ROI_PATH = Path(__file__).parent.parent / "data" / "roi_mask_fsaverage5.npz"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preds", required=True, help="path to preds.npy from cloud TRIBE run")
    ap.add_argument("--out", required=True, help="path to write the profile JSON")
    ap.add_argument("--roi", default=str(DEFAULT_ROI_PATH), help="ROI mask .npz")
    # India context flags
    ap.add_argument("--platform", default="reels")
    ap.add_argument("--language", default="hindi_english_mix")
    ap.add_argument("--no-music", action="store_true")
    ap.add_argument("--no-voiceover", action="store_true")
    ap.add_argument("--celebrity", action="store_true")
    ap.add_argument("--festive", action="store_true")
    args = ap.parse_args()

    preds = np.load(args.preds)
    print(f"Loaded preds: shape={preds.shape}, dtype={preds.dtype}")

    roi_file = np.load(args.roi)
    roi = {k: roi_file[k] for k in roi_file.files}
    missing = REQUIRED_ROIS - set(roi.keys())
    if missing:
        sys.exit(f"ROI mask missing required regions: {sorted(missing)}")

    ctx = IndiaContext(
        platform=args.platform,
        language=args.language,
        has_music=not args.no_music,
        has_voiceover=not args.no_voiceover,
        has_celebrity=args.celebrity,
        festive_context=args.festive,
    )

    profile = build_profile(preds, roi, ctx=ctx)
    profile["preds_path"] = str(Path(args.preds).resolve())
    profile["preds_shape"] = list(preds.shape)
    profile["context"] = asdict(ctx)

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(profile, indent=2, default=float))

    # Summary print
    print("\n" + "=" * 70)
    print(f"PROFILE — {Path(args.preds).stem}")
    print("=" * 70)
    for dim in ["attention_capture", "memory_encoding", "cognitive_fluency",
                "behavioral_intent", "contextual_fit"]:
        c = profile[dim].get("composite", "-")
        if isinstance(c, float):
            print(f"  {dim:22s} composite = {c:+.4f}")
    em = profile["emotional_response"]
    print(f"  emotional_response     valence={em['valence']:+.3f} arousal={em['arousal']:.3f}")
    if profile.get("diagnostic_flags"):
        print("\nDiagnostic flags:")
        for f in profile["diagnostic_flags"]:
            print(f"  LOW {f['low']}: {f['fix']}")
    print(f"\nSaved → {args.out}")


if __name__ == "__main__":
    main()
