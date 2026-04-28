"""
TRIBE v2 inference on Kaggle GPU.

Runs inside a Kaggle kernel (notebook). Reads video from the attached dataset
('tribe-input-data'), runs TRIBE.predict(), saves raw (T, 20484) numpy preds
to /kaggle/working/preds.npy.

Local code downloads preds.npy + builds the 7-dim profile locally using our
ROI mask. This keeps the kernel minimal and lets us iterate on ROI/diagnostics
without re-running expensive GPU inference.

Setup once on Kaggle:
1. Create kernel via API (kaggle_runner.py push)
2. Attach dataset 'username/tribe-input-data' (videos go here)
3. Enable GPU accelerator (T4×2)
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

INPUT_DIR = Path("/kaggle/input/tribe-input-data")
OUTPUT_DIR = Path("/kaggle/working")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def install_tribe() -> None:
    """Install TRIBE and deps. Cached after first run via Kaggle's persistent env."""
    print("Installing TRIBE v2 ...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q",
                           "tribev2 @ git+https://github.com/facebookresearch/tribev2.git"])


def find_video() -> Path:
    """Find the .mp4 in the input dataset."""
    mp4s = list(INPUT_DIR.glob("*.mp4"))
    if not mp4s:
        raise FileNotFoundError(f"No .mp4 in {INPUT_DIR}. Files: {list(INPUT_DIR.iterdir())}")
    if len(mp4s) > 1:
        print(f"WARN: multiple mp4s, using {mp4s[0]}")
    return mp4s[0]


def main() -> None:
    install_tribe()

    from tribev2 import TribeModel
    import torch

    print(f"CUDA: {torch.cuda.is_available()}, "
          f"device: {torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'none'}")

    cache = OUTPUT_DIR / "tribe_cache"
    cache.mkdir(exist_ok=True)
    print("Loading TribeModel.from_pretrained(facebook/tribev2) ...")
    model = TribeModel.from_pretrained("facebook/tribev2", cache_folder=str(cache),
                                       device="cuda" if torch.cuda.is_available() else "cpu")

    video = find_video()
    print(f"Scoring video: {video}")
    events = model.get_events_dataframe(video_path=str(video))
    preds, _ = model.predict(events=events, verbose=True)
    print(f"preds.shape = {preds.shape}")

    out_npy = OUTPUT_DIR / "preds.npy"
    np.save(out_npy, preds)
    metadata = {
        "video_filename": video.name,
        "preds_shape": list(preds.shape),
        "preds_dtype": str(preds.dtype),
        "tr_seconds": 1.0,
        "n_vertices": int(preds.shape[1]),
    }
    (OUTPUT_DIR / "metadata.json").write_text(json.dumps(metadata, indent=2))
    print(f"Saved {out_npy} ({out_npy.stat().st_size / 1024:.1f} KB) + metadata.json")


if __name__ == "__main__":
    main()
