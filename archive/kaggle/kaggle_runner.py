"""
Local-side runner for TRIBE scoring on Kaggle.

Workflow:
  1. Upload video to a Kaggle dataset (creates a new version each run)
  2. Push the kernel — Kaggle auto-runs it on GPU
  3. Poll kernel status every 30s until "complete"
  4. Download the output (preds.npy + metadata.json)
  5. Return path to local preds.npy

The kernel + dataset names are derived from your Kaggle username, read from
~/.kaggle/kaggle.json (the standard Kaggle API auth file).

ONE-TIME SETUP (do this in your browser):
  1. Sign up at kaggle.com (free, no card)
  2. Visit kaggle.com/settings → "Create New API Token"
  3. Save the downloaded kaggle.json to ~/.kaggle/kaggle.json
  4. Run: chmod 600 ~/.kaggle/kaggle.json
  5. From this project: layer3_5/kaggle_runner.py --setup
     (creates the dataset + kernel scaffolding on Kaggle)

PER-VIDEO SCORE:
  layer3_5/kaggle_runner.py --video data/test_clips/<your>.mp4
  → outputs data/tribe_predictions/<your>.npy + metadata.json

After that, build_profile() runs locally on the downloaded preds.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
KERNEL_DIR = Path(__file__).parent / "kaggle_kernel"
DATASET_NAME = "tribe-input-data"
KERNEL_NAME = "tribe-score"


def kaggle_username() -> str:
    cfg = Path.home() / ".kaggle" / "kaggle.json"
    if not cfg.exists():
        sys.exit("~/.kaggle/kaggle.json not found. See setup instructions in this file's docstring.")
    return json.loads(cfg.read_text())["username"]


def render_kernel_metadata(username: str) -> None:
    """Replace USERNAME placeholder in kernel-metadata.json with actual username."""
    meta_template = (KERNEL_DIR / "kernel-metadata.json").read_text()
    rendered = meta_template.replace("USERNAME", username)
    (KERNEL_DIR / "kernel-metadata.json").write_text(rendered)


def kaggle(*args: str, capture: bool = False) -> str:
    """Run a kaggle CLI command, capture stdout if requested."""
    cmd = ["kaggle"] + list(args)
    print(f"  $ {' '.join(cmd)}")
    if capture:
        return subprocess.check_output(cmd, text=True)
    subprocess.check_call(cmd)
    return ""


# ── One-time setup ────────────────────────────────────────────────────────────

def setup() -> None:
    """Create the dataset + kernel on Kaggle. Run once."""
    user = kaggle_username()
    print(f"Setting up Kaggle resources under user: {user}")

    # 1. Dataset to hold uploaded videos
    ds_dir = Path("/tmp/tribe-input-data-init")
    ds_dir.mkdir(parents=True, exist_ok=True)
    (ds_dir / "README.md").write_text("# tribe-input-data\nVideos to be scored by TRIBE.\n")
    metadata = {
        "title": DATASET_NAME,
        "id": f"{user}/{DATASET_NAME}",
        "licenses": [{"name": "CC0-1.0"}],
    }
    (ds_dir / "dataset-metadata.json").write_text(json.dumps(metadata, indent=2))
    print(f"\n[1/2] Creating dataset {user}/{DATASET_NAME} ...")
    try:
        kaggle("datasets", "create", "-p", str(ds_dir))
    except subprocess.CalledProcessError as e:
        print(f"  (dataset may already exist — that's OK: {e})")

    # 2. Kernel — render metadata first, then push
    render_kernel_metadata(user)
    print(f"\n[2/2] Creating kernel {user}/{KERNEL_NAME} ...")
    kaggle("kernels", "push", "-p", str(KERNEL_DIR))

    print(f"\n✅ Setup complete.")
    print(f"   Dataset: kaggle.com/{user}/{DATASET_NAME}")
    print(f"   Kernel:  kaggle.com/code/{user}/{KERNEL_NAME}")
    print(f"\nFrom now on, score a video with:")
    print(f"   layer3_5/kaggle_runner.py --video <path/to/video.mp4>")


# ── Per-score run ─────────────────────────────────────────────────────────────

def upload_video(video_path: Path, user: str) -> None:
    """Push a new version of the dataset with this video."""
    staging = Path("/tmp/tribe-input-data-staging")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)

    # Copy video + dataset-metadata.json
    shutil.copy(video_path, staging / video_path.name)
    metadata = {
        "title": DATASET_NAME,
        "id": f"{user}/{DATASET_NAME}",
        "licenses": [{"name": "CC0-1.0"}],
    }
    (staging / "dataset-metadata.json").write_text(json.dumps(metadata, indent=2))

    print(f"Uploading {video_path.name} to {user}/{DATASET_NAME} ...")
    kaggle("datasets", "version", "-p", str(staging),
           "-m", f"video {video_path.name} for TRIBE scoring")


def trigger_kernel(user: str) -> str:
    """Push the kernel — Kaggle auto-queues it for execution."""
    render_kernel_metadata(user)
    print(f"Triggering kernel {user}/{KERNEL_NAME} ...")
    kaggle("kernels", "push", "-p", str(KERNEL_DIR))
    return f"{user}/{KERNEL_NAME}"


def poll_until_complete(kernel_slug: str, timeout_s: int = 1200) -> str:
    """Poll kernel status until 'complete' or timeout. Return final status."""
    start = time.time()
    last_status = ""
    while time.time() - start < timeout_s:
        out = kaggle("kernels", "status", kernel_slug, capture=True)
        # status lines come back like: 'queued' / 'running' / 'complete' / 'error'
        line = out.strip().lower()
        if line != last_status:
            print(f"  [{int(time.time()-start)}s] {line}")
            last_status = line
        if "complete" in line:
            return "complete"
        if "error" in line:
            return "error"
        time.sleep(30)
    return "timeout"


def download_output(kernel_slug: str, dest_dir: Path) -> tuple[Path, dict]:
    """Download the kernel's outputs to dest_dir. Return (preds_npy_path, metadata)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    print(f"Downloading kernel output to {dest_dir} ...")
    kaggle("kernels", "output", kernel_slug, "-p", str(dest_dir))
    npy = dest_dir / "preds.npy"
    meta = dest_dir / "metadata.json"
    if not npy.exists():
        sys.exit(f"preds.npy not in kernel output. Files: {list(dest_dir.iterdir())}")
    return npy, json.loads(meta.read_text()) if meta.exists() else {}


def score(video_path: Path) -> tuple[Path, dict]:
    """Full Kaggle round-trip: upload → run → download. Returns (preds.npy path, metadata)."""
    user = kaggle_username()
    upload_video(video_path, user)
    kernel_slug = trigger_kernel(user)
    status = poll_until_complete(kernel_slug)
    if status != "complete":
        sys.exit(f"Kernel did not complete: {status}. Check kaggle.com/code/{kernel_slug}/log")
    out_dir = ROOT / "data" / "tribe_predictions" / video_path.stem
    return download_output(kernel_slug, out_dir)


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--setup", action="store_true", help="one-time: create Kaggle dataset + kernel")
    ap.add_argument("--video", help="path to mp4 to score")
    args = ap.parse_args()

    if args.setup:
        setup()
        return

    if not args.video:
        sys.exit("Pass --video <path> or --setup")

    video = Path(args.video).expanduser().resolve()
    if not video.exists():
        sys.exit(f"Video not found: {video}")

    npy_path, meta = score(video)
    print(f"\n✅ Done.")
    print(f"  preds: {npy_path} (shape={meta.get('preds_shape')})")
    print(f"  metadata: {meta}")
    print(f"\nNext: run build_profile from this preds.npy + ROI mask:")
    print(f"  /Users/diyasaraf/tribev2/venv/bin/python3 layer3_5/tribe_scorer.py --from-preds {npy_path}")


if __name__ == "__main__":
    main()
