"""
Build per-ad attribution files for competitor ads that have BOTH:
  - data/competitor_event_logs/<stem>.json
  - data/tribe_predictions/<stem>/preds.npy

This is the batch wrapper around attribute_event_signals.py.

Usage:
  venv/bin/python3 4_tribe/build_competitor_attribution_batch.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
EVENT_LOG_DIR = ROOT / "data" / "competitor_event_logs"
TRIBE_DIR = ROOT / "data" / "tribe_predictions"
OUT_DIR = ROOT / "data" / "attribution"


def main():
    stems_with_logs = {p.stem for p in EVENT_LOG_DIR.glob("*.json")}
    stems_with_preds = {p.parent.name for p in TRIBE_DIR.glob("*/preds.npy")}
    matched = sorted(stems_with_logs & stems_with_preds)
    missing_preds = sorted(stems_with_logs - stems_with_preds)

    summary = {
        "event_logs": len(stems_with_logs),
        "tribe_preds": len(stems_with_preds),
        "matched": len(matched),
        "missing_preds": missing_preds,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "batch_status.json").write_text(json.dumps(summary, indent=2))

    print(f"Competitor event logs: {len(stems_with_logs)}")
    print(f"TRIBE preds available: {len(stems_with_preds)}")
    print(f"Matched stems:         {len(matched)}")
    if missing_preds:
        print("\nMissing TRIBE preds for competitor stems:")
        for stem in missing_preds[:20]:
            print(f"  - {stem}")

    if not matched:
        print("\nNo matched competitor stems yet. Score competitor videos through TRIBE first.")
        return

    for i, stem in enumerate(matched, start=1):
        preds = TRIBE_DIR / stem / "preds.npy"
        print(f"\n[{i}/{len(matched)}] attributing {stem}")
        subprocess.run(
            [
                sys.executable,
                str(Path(__file__).parent / "attribute_event_signals.py"),
                "--stem", stem,
                "--preds", str(preds),
                "--out-dir", str(OUT_DIR),
            ],
            check=True,
        )

    print(f"\nDone. Attribution outputs saved under {OUT_DIR}/<stem>/")


if __name__ == "__main__":
    main()
