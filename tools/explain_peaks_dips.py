"""
For every TRIBE-scored ad, extract a video frame at each peak/dip and ask
Gemini Vision to describe — in marketer English — what's actually happening
and why this beat likely peaks/dips, comparing against the rest of the cohort.

Replaces the static suggest_fix() templates with real per-moment analysis.

Output: data/peak_explanations.json — a flat dict keyed by
  "<ad_id>::<metric>::<kind>::<t>"
with values { what_actually_happened, why_likely, cohort_note }.

Frames are cached at data/peak_frames/<ad_id>__<metric>__<kind>__<t>.jpg
so re-runs are cheap (skip if frame + explanation both exist).

Run:
  venv/bin/python3 tools/explain_peaks_dips.py
  venv/bin/python3 tools/explain_peaks_dips.py --ad-id 3844531592455035 --refresh
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from common.vertex_client import get_vertex_client  # noqa: E402
from graph_models import (  # noqa: E402
    METRIC_DEFS,
    build_graph_model,
    profile_dirs,
)

FRAMES_DIR = ROOT / "data" / "peak_frames"
EXPLANATIONS_PATH = ROOT / "data" / "peak_explanations.json"
COMPETITOR_VIDEO_DIR = ROOT / "data" / "competitor_videos"
OUR_VIDEO_DIRS = [
    ROOT / "data" / "generated_ads",
    ROOT / "data" / "test_clips",
]

VISION_MODEL = "gemini-2.5-pro"

SYSTEM = (
    "You analyse a single video frame from an Indian D2C ad. You speak to a "
    "non-technical marketer who knows the product but not neuroscience. Plain, "
    "concrete English. No jargon. Honest about uncertainty — use 'likely' / "
    "'tends to', never claim causation. ≤ 2 short sentences per field."
)

PROMPT = """\
This frame is from a TRIBE-scored Indian D2C ad. TRIBE predicts neural response.
The frame timestamp is {t:.1f}s into the video.

Metric: {metric_label} → {value}/100 ({delta:+} vs the 50 baseline)
This is a {kind} on the {metric_label} timeline.

Per-second event log from this beat:
  Voiceover words: {voiceover!r}
  On-screen text:  {overlay!r}
  Shot:            {shot}

Cohort context ({cohort_n} other ads in the same product type, TRIBE-scored):
{cohort_note}

Look at the frame AND consider the event-log row above. Return a strict JSON
object — no markdown, no prose around it:

{{
  "what_actually_happened": "<1 short sentence describing what's literally in this frame: who/what is on screen, action, key visual element. Plain English.>",
  "why_likely": "<1 short sentence explaining why this beat likely scores high/low on {metric_label}, grounded in the frame + event log. Use 'likely' / 'tends to'. No causation claims.>",
  "cohort_note": "<1 short sentence comparing to the cohort if useful. Use 'in this cohort' / 'unlike most ads here'. Empty string if no useful comparison.>"
}}
"""


def video_path_for(ad_id: str) -> Path | None:
    """Locate the source mp4 for an ad. Competitors live in competitor_videos/;
    our generated ads can live in generated_ads/ or test_clips/."""
    if ad_id.isdigit():
        p = COMPETITOR_VIDEO_DIR / f"{ad_id}.mp4"
        return p if p.exists() else None
    for d in OUR_VIDEO_DIRS:
        p = d / f"{ad_id}.mp4"
        if p.exists():
            return p
    return None


def extract_frame(video_path: Path, t: float, out_path: Path) -> bool:
    """Pull a single frame at time t into out_path as a JPG. Returns True on
    success. We use -ss BEFORE -i for keyframe-near-fast seeking; that's
    accurate enough for marketer-facing context (within ~30ms)."""
    if out_path.exists():
        return True
    out_path.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        [
            "ffmpeg", "-y", "-ss", f"{max(0.0, t):.2f}",
            "-i", str(video_path),
            "-frames:v", "1", "-q:v", "2",
            str(out_path),
        ],
        capture_output=True, text=True,
    )
    return res.returncode == 0 and out_path.exists()


def cohort_context_at_t(model: dict, metric_key: str, t: float, all_models: list[dict]) -> tuple[str, int]:
    """For an ad's peak/dip at time t, summarise how the cohort behaves at
    the same time. Returns (text, n_in_cohort)."""
    cohort = [
        m for m in all_models
        if m.get("ad_id") != model["ad_id"]
        and m.get("kind") == "competitor"
        and m.get("category") == model.get("category")
        and m.get("timeline")
    ]
    if not cohort:
        return ("(no other TRIBE-scored ads in this cohort)", 0)
    # Find values at the nearest timeline index
    target_t = float(t)
    cohort_vals = []
    for m in cohort:
        timeline = m["timeline"]
        # Pick nearest row to target_t
        nearest = min(timeline, key=lambda row: abs(float(row["t"]) - target_t))
        cohort_vals.append(float(nearest.get(metric_key, 50)))
    if not cohort_vals:
        return ("(no values found)", 0)
    avg = sum(cohort_vals) / len(cohort_vals)
    spread = max(cohort_vals) - min(cohort_vals)
    return (
        f"At ~{target_t:.1f}s, the cohort averages {avg:.0f}/100 on {metric_key} "
        f"(range {min(cohort_vals):.0f}–{max(cohort_vals):.0f}, n={len(cohort_vals)}).",
        len(cohort_vals),
    )


def explain_one(client, frame_path: Path, peak_row: dict, metric_key: str, metric_label: str, kind: str, cohort_text: str, cohort_n: int) -> dict:
    """Call Gemini Vision with the frame + event-log context. Returns the
    parsed JSON, or an _error dict on failure."""
    from google.genai import types

    frame_bytes = frame_path.read_bytes()
    shot_descriptor = peak_row.get("creative_driver") or peak_row.get("what_happened", "")
    prompt = PROMPT.format(
        t=peak_row["t"],
        metric_label=metric_label,
        value=peak_row["value"],
        delta=peak_row["delta_vs_baseline"],
        kind=kind,
        voiceover=peak_row.get("voiceover", "") or "(silent)",
        overlay=peak_row.get("overlay", "") or "(none)",
        shot=shot_descriptor or "(no shot descriptor)",
        cohort_n=cohort_n,
        cohort_note=cohort_text,
    )

    try:
        response = client.models.generate_content(
            model=VISION_MODEL,
            contents=[
                types.Content(
                    role="user",
                    parts=[
                        types.Part.from_bytes(data=frame_bytes, mime_type="image/jpeg"),
                        types.Part.from_text(text=prompt),
                    ],
                ),
            ],
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM,
                response_mime_type="application/json",
                temperature=0.2,
            ),
        )
    except Exception as e:
        return {"_error": f"{type(e).__name__}: {e}"[:200]}

    text = getattr(response, "text", "") or ""
    try:
        out = json.loads(text)
        # sanity-check expected keys
        for k in ("what_actually_happened", "why_likely", "cohort_note"):
            out.setdefault(k, "")
        return out
    except Exception as e:
        return {"_error": f"parse: {e}"[:200], "raw": text[:200]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ad-id", help="run only for this ad_id; default = all TRIBE-scored")
    ap.add_argument("--refresh", action="store_true", help="re-run even if cached explanation exists")
    ap.add_argument("--top-n", type=int, default=2,
                    help="how many peaks + dips per (ad, metric); default 2")
    args = ap.parse_args()

    # Load all current graph_models for cohort context
    all_models: list[dict] = []
    for d in profile_dirs():
        try:
            m = build_graph_model(d.name, refresh=False, include_averages=False)
            all_models.append(m)
        except FileNotFoundError:
            continue

    targets = (
        [m for m in all_models if m["ad_id"] == args.ad_id]
        if args.ad_id else all_models
    )
    if not targets:
        sys.exit(f"No graph_model for {args.ad_id!r}" if args.ad_id else "No TRIBE-scored ads")

    cache: dict = {}
    if EXPLANATIONS_PATH.exists():
        cache = json.loads(EXPLANATIONS_PATH.read_text())

    client = get_vertex_client()
    new_calls = 0
    skipped = 0
    failed = 0
    started = time.time()

    for model in targets:
        ad_id = model["ad_id"]
        video = video_path_for(ad_id)
        if not video:
            print(f"  [skip] {ad_id}: no source video found")
            continue
        category = model.get("category", "?")
        print(f"\n=== {ad_id} ({model.get('kind')}, {category}) ===")
        for metric_key, cfg in METRIC_DEFS.items():
            if metric_key == "composite":
                continue  # composite is a derived score, not a real TRIBE dim
            metric_label = cfg["label"]
            summary = (model.get("summaries") or {}).get(metric_key, {})
            for kind in ("peaks", "dips"):
                rows = (summary.get(kind) or [])[: args.top_n]
                for row in rows:
                    t = float(row["t"])
                    cache_key = f"{ad_id}::{metric_key}::{kind[:-1]}::{t:.2f}"
                    if not args.refresh and cache_key in cache and "_error" not in cache[cache_key]:
                        skipped += 1
                        continue
                    frame_path = FRAMES_DIR / f"{ad_id}__{metric_key}__{kind[:-1]}__{t:05.2f}.jpg"
                    if not extract_frame(video, t, frame_path):
                        print(f"  [frame fail] {ad_id} {metric_key} {kind[:-1]} t={t}")
                        failed += 1
                        continue
                    cohort_text, cohort_n = cohort_context_at_t(model, metric_key, t, all_models)
                    explanation = explain_one(
                        client, frame_path, row, metric_key, metric_label,
                        kind[:-1], cohort_text, cohort_n,
                    )
                    cache[cache_key] = explanation
                    new_calls += 1
                    if "_error" in explanation:
                        print(f"  [vision fail] {metric_key} {kind[:-1]} t={t:.2f}s — {explanation['_error']}")
                        failed += 1
                    else:
                        what = explanation.get("what_actually_happened", "")
                        print(f"  ✓ {metric_label:18s} {kind[:-1]:4s} {t:5.2f}s — {what[:90]}")
                    # Persist cache on every successful call so a crash doesn't lose work
                    EXPLANATIONS_PATH.write_text(json.dumps(cache, indent=2, ensure_ascii=False))
                    time.sleep(0.4)

    elapsed = time.time() - started
    print(f"\n✅ {new_calls} new explanations · {skipped} cached · {failed} failed · {elapsed:.0f}s")
    print(f"   cache → {EXPLANATIONS_PATH.relative_to(ROOT)}")
    print(f"   frames → {FRAMES_DIR.relative_to(ROOT)}/")


if __name__ == "__main__":
    main()
