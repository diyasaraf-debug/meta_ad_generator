"""
Download competitor ad videos for ads running ≥ MIN_DAYS.

Long-running ads are market-validated — Meta's algorithm kills bad creative
within days, so an ad still running after 30 days has paid for itself. These
are the ads worth reverse-engineering.

Output:
  data/competitor_videos/<library_id>.mp4

Run:
  venv/bin/python3 2_competitors/download_long_runners.py [--min-days 30] [--limit 100]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).parent.parent
ADS_PATH = ROOT / "data" / "competitor_ads.json"
OUT_DIR = ROOT / "data" / "competitor_videos"


def download_video(url: str, out_path: Path, timeout: int = 60) -> bool:
    """Download a single mp4 with reasonable timeout. Returns True on success."""
    if not url:
        return False
    if out_path.exists() and out_path.stat().st_size > 1000:
        return True   # already downloaded
    try:
        req = Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36",
            "Referer": "https://www.facebook.com/",
        })
        with urlopen(req, timeout=timeout) as resp:
            data = resp.read()
        if len(data) < 1000:
            return False
        out_path.write_bytes(data)
        return True
    except Exception as e:
        print(f"  download failed: {e}")
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-days", type=int, default=30,
                    help="only download ads running ≥ this many days")
    ap.add_argument("--limit", type=int, default=100,
                    help="cap total downloads")
    ap.add_argument("--format", default="video", choices=["video", "image", "all"])
    args = ap.parse_args()

    if not ADS_PATH.exists():
        sys.exit(f"{ADS_PATH} missing — run scraper first")
    ads = json.loads(ADS_PATH.read_text())

    # Filter: long-running + has video URL
    candidates = [
        a for a in ads
        if a.get("days_running") is not None
        and a["days_running"] >= args.min_days
        and (args.format == "all" or a.get("format") == args.format)
        and (a.get("video_url") or a.get("image_url"))
    ]
    candidates.sort(key=lambda a: a.get("days_running") or 0, reverse=True)
    candidates = candidates[: args.limit]

    print(f"Found {len(candidates)} ads running ≥ {args.min_days}d (capped at {args.limit})")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    ok, fail = 0, 0
    for i, ad in enumerate(candidates):
        url = ad.get("video_url") or ad.get("image_url")
        ext = ".mp4" if ad.get("video_url") else ".jpg"
        lib_id = ad.get("library_id") or f"unknown_{i}"
        out_path = OUT_DIR / f"{lib_id}{ext}"
        print(f"  [{i+1}/{len(candidates)}] {ad['brand']} ({ad['days_running']}d) → {out_path.name}")
        if download_video(url, out_path):
            ok += 1
        else:
            fail += 1
        time.sleep(0.5)   # be polite

    print(f"\n✅ {ok} downloaded, {fail} failed")
    print(f"Files in: {OUT_DIR}")


if __name__ == "__main__":
    main()
