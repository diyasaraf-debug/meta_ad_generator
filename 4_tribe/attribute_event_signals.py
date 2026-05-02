"""
Join per-second event logs with TRIBE predictions to surface likely drivers.

This is the missing bridge between:
  - 2_competitors/event_log_extractor.py
  - raw TRIBE preds.npy / profile.json

Goal:
  For one ad, answer questions like:
    - what was on screen when attention proxy was highest?
    - which words/overlays/shots co-occurred with high memory proxy?
    - which shot angles or sound cues appear disproportionately often in
      the top-scoring seconds for a dimension?

This is intentionally framed as attribution / co-occurrence, not causality.
TRIBE's final diagnostic dimensions are windowed aggregates; here we derive
per-second proxy scores from the same ROIs so we can inspect timing.

Usage:
  venv/bin/python3 4_tribe/attribute_event_signals.py \
      --stem 1171488621550805 \
      --preds data/tribe_predictions/1171488621550805/preds.npy \
      --profile data/tribe_predictions/1171488621550805/profile.json
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).parent.parent
DEFAULT_EVENT_LOG_DIR = ROOT / "data" / "competitor_event_logs"
DEFAULT_TRIBE_DIR = ROOT / "data" / "tribe_predictions"
DEFAULT_ROI_PATH = ROOT / "data" / "roi_mask_fsaverage5.npz"
DEFAULT_OUT_DIR = ROOT / "data" / "attribution"


def load_json(path: Path) -> Any:
    return json.loads(path.read_text())


def load_roi(path: Path) -> dict[str, np.ndarray]:
    f = np.load(path)
    return {k: f[k] for k in f.files}


def mean_at(preds: np.ndarray, t: int, idx: np.ndarray) -> float:
    return float(preds[t, idx].mean())


def std_at(preds: np.ndarray, t: int, idx: np.ndarray) -> float:
    return float(preds[t, idx].std())


def max_at(preds: np.ndarray, t: int, idx: np.ndarray) -> float:
    return float(preds[t, idx].max())


def build_second_proxies(preds: np.ndarray, roi: dict[str, np.ndarray]) -> list[dict[str, float]]:
    """Per-second proxy metrics derived from the same ROI families as the aggregate profile.

    These are not identical to the final 7-dim profile formulas because those rely on
    temporal windows and cross-time coupling. Here we want second-level inspectability.
    """
    rows: list[dict[str, float]] = []
    for t in range(preds.shape[0]):
        attention = (
            0.5 * max_at(preds, t, roi["visual"]) +
            0.3 * mean_at(preds, t, roi["salience"]) +
            0.2 * std_at(preds, t, roi["auditory"])
        )
        emotional_valence = mean_at(preds, t, roi["striatum"]) - mean_at(preds, t, roi["amygdala"])
        emotional_arousal = 0.5 * (
            std_at(preds, t, roi["amygdala"]) + std_at(preds, t, roi["insula"])
        )
        memory = (
            0.55 * mean_at(preds, t, roi["hippocampus"]) +
            0.25 * mean_at(preds, t, roi["temporal"]) +
            0.20 * (-std_at(preds, t, roi["fpn"]))
        )
        fluency = (
            0.45 * (-mean_at(preds, t, roi["dmn"])) +
            0.30 * mean_at(preds, t, roi["language"]) +
            0.25 * (-std_at(preds, t, roi["fpn"]))
        )
        intent = (
            0.45 * mean_at(preds, t, roi["striatum"]) +
            0.35 * mean_at(preds, t, roi["premotor"]) +
            0.20 * mean_at(preds, t, roi["mpfc"])
        )
        contextual_fit = (
            0.30 * mean_at(preds, t, roi["auditory"]) +
            0.25 * mean_at(preds, t, roi["language"]) +
            0.25 * mean_at(preds, t, roi["fusiform"]) +
            0.20 * max_at(preds, t, roi["visual"])
        )
        rows.append({
            "attention_proxy": attention,
            "memory_proxy": memory,
            "fluency_proxy": fluency,
            "intent_proxy": intent,
            "contextual_fit_proxy": contextual_fit,
            "emotional_valence_proxy": emotional_valence,
            "emotional_arousal_proxy": emotional_arousal,
        })
    return rows


def feature_tokens(event: dict) -> dict[str, list[str]]:
    shot = event.get("shot", {})
    lighting = event.get("lighting", {})
    subj = event.get("subject_detail", {})
    prod = event.get("product_detail", {})
    audio = event.get("audio", {})
    transitions = event.get("transitions", {})

    out: dict[str, list[str]] = defaultdict(list)
    for group, mapping in [
        ("shot", shot),
        ("lighting", lighting),
        ("subject_detail", subj),
        ("product_detail", prod),
        ("audio", audio),
        ("transitions", transitions),
    ]:
        for key, value in mapping.items():
            if value in (None, "", "n/a", False):
                continue
            if isinstance(value, bool):
                out[group].append(f"{group}.{key}=true")
                continue
            if key in ("music_instruments", "sfx", "color") and isinstance(value, str):
                parts = [p.strip().lower() for p in value.split(",") if p.strip()]
                out[group].extend(f"{group}.{key}~{p}" for p in parts)
            else:
                out[group].append(f"{group}.{key}={str(value).strip().lower()}")

    if event.get("voiceover_words"):
        out["voiceover"].append(f"voiceover={event['voiceover_words'].strip().lower()}")
    if event.get("text_overlay"):
        out["overlay"].append(f"overlay={event['text_overlay'].strip().lower()}")
    return out


def dimension_summary(name: str, rows: list[dict], events: list[dict], top_k: int = 5) -> dict:
    ranked = sorted(rows, key=lambda r: r[name], reverse=True)
    cutoff_idx = max(1, int(round(0.2 * len(ranked))))
    top_rows = ranked[:cutoff_idx]
    top_seconds = {r["t"] for r in top_rows}

    baseline_counter = Counter()
    top_counter = Counter()
    top_moments = []
    for event in events:
        tokens = feature_tokens(event)
        all_tokens = [tok for toks in tokens.values() for tok in toks]
        baseline_counter.update(all_tokens)
        if event["t"] in top_seconds:
            top_counter.update(all_tokens)

    baseline_total = sum(baseline_counter.values()) or 1
    top_total = sum(top_counter.values()) or 1

    enriched = []
    for tok, count in top_counter.most_common(50):
        top_rate = count / top_total
        base_rate = baseline_counter.get(tok, 0) / baseline_total
        if top_rate < 0.03:
            continue
        lift = float("inf") if base_rate == 0 else top_rate / base_rate
        if lift < 1.2:
            continue
        enriched.append({
            "feature": tok,
            "top_count": count,
            "top_rate": round(top_rate, 4),
            "baseline_rate": round(base_rate, 4),
            "lift": round(lift, 3) if np.isfinite(lift) else "inf",
        })
    enriched = enriched[:20]

    for row in ranked[:top_k]:
        e = events[row["t"]]
        top_moments.append({
            "t": row["t"],
            "score": round(float(row[name]), 4),
            "voiceover_words": e.get("voiceover_words", ""),
            "text_overlay": e.get("text_overlay", ""),
            "shot": e.get("shot", {}),
            "audio": e.get("audio", {}),
        })

    return {
        "dimension": name,
        "top_seconds_count": len(top_seconds),
        "top_moments": top_moments,
        "enriched_features": enriched,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stem", required=True, help="ad/library stem used for event log lookup")
    ap.add_argument("--event-log", default=None)
    ap.add_argument("--preds", required=True)
    ap.add_argument("--profile", default=None)
    ap.add_argument("--roi", default=str(DEFAULT_ROI_PATH))
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    args = ap.parse_args()

    event_log_path = Path(args.event_log) if args.event_log else (DEFAULT_EVENT_LOG_DIR / f"{args.stem}.json")
    preds_path = Path(args.preds)
    profile_path = Path(args.profile) if args.profile else (DEFAULT_TRIBE_DIR / args.stem / "profile.json")

    if not event_log_path.exists():
        raise SystemExit(f"Event log missing: {event_log_path}")
    if not preds_path.exists():
        raise SystemExit(f"Preds missing: {preds_path}")

    events = load_json(event_log_path)
    if not isinstance(events, list) or not events or "_error" in (events[0] or {}):
        raise SystemExit(f"Invalid event log: {event_log_path}")

    preds = np.load(preds_path)
    roi = load_roi(Path(args.roi))
    second_proxies = build_second_proxies(preds, roi)

    n = min(len(events), len(second_proxies))
    if n == 0:
        raise SystemExit("No aligned seconds between event log and preds")

    aligned_rows = []
    for t in range(n):
        aligned_rows.append({
            "t": t,
            **second_proxies[t],
        })

    dimensions = [
        "attention_proxy",
        "memory_proxy",
        "fluency_proxy",
        "intent_proxy",
        "contextual_fit_proxy",
        "emotional_valence_proxy",
        "emotional_arousal_proxy",
    ]
    summaries = [dimension_summary(dim, aligned_rows, events[:n]) for dim in dimensions]

    out = {
        "stem": args.stem,
        "event_log_path": str(event_log_path.resolve()),
        "preds_path": str(preds_path.resolve()),
        "profile_path": str(profile_path.resolve()) if profile_path.exists() else None,
        "aligned_seconds": n,
        "per_second_proxies": aligned_rows,
        "dimension_summaries": summaries,
    }

    out_dir = Path(args.out_dir) / args.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "event_attribution.json"
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False))

    print(f"Saved attribution -> {out_path}")
    for summary in summaries[:5]:
        print(f"\n[{summary['dimension']}]")
        for item in summary["enriched_features"][:5]:
            print(
                f"  {item['feature']}  lift={item['lift']}  "
                f"top_rate={item['top_rate']} baseline={item['baseline_rate']}"
            )


if __name__ == "__main__":
    main()
