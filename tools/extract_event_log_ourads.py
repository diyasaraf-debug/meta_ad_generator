"""
Run event_log_extractor on our 2 TRIBE-scored own-ad mp4s.

The default extractor scans data/competitor_videos/. Our ads live in
data/generated_ads/ and data/test_clips/, with non-numeric ids. This wrapper
calls the extractor's core function directly per file and writes the result
to data/competitor_event_logs/<our_ad_id>.json (the same dir Analyze reads
from), so the dashboard picks them up without further wiring.

Run:
  venv/bin/python3 tools/extract_event_log_ourads.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "2_competitors"))

from event_log_extractor import extract_event_log  # noqa: E402
from common.vertex_client import get_vertex_client  # noqa: E402

TARGETS = [
    {
        "ad_id": "ang-con-trapped-oil-texture-light-test",
        "video": ROOT / "data" / "generated_ads" / "ang-con-trapped-oil-texture-light-test.mp4",
        "brand": "Mamaearth",
        "hook": "Sunscreen that doesn't trap oil — afternoon shine, gone.",
        "days_running": 0,
    },
    {
        "ad_id": "ang-acne-stubborn-bumps",
        "video": ROOT / "data" / "test_clips" / "ang-acne-stubborn-bumps.mp4",
        "brand": "Mamaearth",
        "hook": "Stubborn bumpy skin? This treatment ladders into your routine.",
        "days_running": 0,
    },
]

OUT_DIR = ROOT / "data" / "competitor_event_logs"


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    client = get_vertex_client()

    for i, target in enumerate(TARGETS):
        ad_id = target["ad_id"]
        video_path = target["video"]
        if not video_path.exists():
            print(f"[{i+1}/{len(TARGETS)}] {ad_id}: video not at {video_path} — skip")
            continue
        out_path = OUT_DIR / f"{ad_id}.json"
        if out_path.exists():
            print(f"[{i+1}/{len(TARGETS)}] {ad_id}: already extracted at {out_path.name} — skip")
            continue

        print(f"[{i+1}/{len(TARGETS)}] {ad_id} ({video_path.stat().st_size/1e6:.1f}MB) — extracting...")
        events = extract_event_log(client, video_path, target)
        if events and "_error" in events[0]:
            print(f"  ⚠ {events[0]['_error']}")
        else:
            print(f"  → {len(events)} per-second entries; written to {out_path.relative_to(ROOT)}")
        out_path.write_text(json.dumps(events, indent=2, ensure_ascii=False))
        time.sleep(0.5)


if __name__ == "__main__":
    main()
