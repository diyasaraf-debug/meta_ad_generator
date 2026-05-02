"""
Vertex AI Veo client (mirrors the auth pattern of gemini_client.py).

Calls Veo 3.1 Lite/Fast on Vertex AI for text-to-video and image-to-video.
Reuses the same service account at GOOGLE_APPLICATION_CREDENTIALS
(/Users/diyasaraf/Downloads/gso-dashboard-creds.json by default).

Costs are billed to your GCP project. Every call appends a row to
data/veo_spend.jsonl so cumulative spend is visible. A configurable budget
cap (env VEO_BUDGET_CAP_USD, default $50/24h) blocks further calls when the
24-hour rolling spend would be exceeded — set VEO_BUDGET_CAP_USD=0 to disable.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

# Spend tracking — one JSONL row per Veo call
_REPO_ROOT = Path(__file__).resolve().parent.parent
SPEND_LEDGER = _REPO_ROOT / "data" / "veo_spend.jsonl"
DEFAULT_BUDGET_CAP_USD = float(os.environ.get("VEO_BUDGET_CAP_USD", "50"))
BUDGET_WINDOW_HOURS = float(os.environ.get("VEO_BUDGET_WINDOW_HOURS", "24"))

# Per-model cost in USD per second of generated video. Sourced from public
# Vertex pricing as of 2026-04. Update if Google changes pricing.
MODEL_COST_PER_SEC = {
    "veo-3.1-generate-preview": 0.40,        # standard, best quality
    "veo-3.1-fast-generate-preview": 0.10,   # fast tier (current default)
    "veo-3.1-lite-generate-preview": 0.05,   # lite tier
    "veo-3.0-generate-preview": 0.40,
}


def estimate_cost_usd(model: str, duration_seconds: int) -> float:
    rate = MODEL_COST_PER_SEC.get(model, 0.10)  # conservative default = fast tier
    return round(rate * duration_seconds, 4)


def _read_recent_spend(window_hours: float = BUDGET_WINDOW_HOURS) -> tuple[float, int]:
    """Sum spend over the last `window_hours`. Returns (usd_total, n_calls)."""
    if not SPEND_LEDGER.exists():
        return (0.0, 0)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=window_hours)
    total = 0.0
    n = 0
    with SPEND_LEDGER.open() as f:
        for line in f:
            try:
                row = json.loads(line)
                ts = datetime.fromisoformat(row["ts"].replace("Z", "+00:00"))
            except Exception:
                continue
            if ts < cutoff:
                continue
            total += float(row.get("estimated_cost_usd", 0) or 0)
            n += 1
    return (round(total, 4), n)


def _record_spend(row: dict) -> None:
    SPEND_LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with SPEND_LEDGER.open("a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")

PROJECT_ID = os.environ.get("GCP_PROJECT_ID", "noted-function-453615-h6")
LOCATION = os.environ.get("VERTEX_LOCATION", "us-central1")
SERVICE_ACCOUNT_PATH = os.environ.get(
    "GOOGLE_APPLICATION_CREDENTIALS",
    "/Users/diyasaraf/Downloads/gso-dashboard-creds.json",
)

# Default model. Lite is the cheapest at $0.05/sec (720p).
DEFAULT_MODEL = os.environ.get("VEO_MODEL", "veo-3.1-fast-generate-preview")
# 'fast' = $0.10/sec but better quality than lite. For testing prefer lite:
#   export VEO_MODEL="veo-3.1-generate-preview"  → standard (best quality, $0.40/sec)
#   export VEO_MODEL="veo-3.1-fast-generate-preview"  → fast (default)


_client = None


def _get_client():
    """Lazy-init the google-genai client with Vertex AI auth.

    Auth precedence:
      1. VEO_CREDENTIALS_PATH env var (explicit service-account JSON for noted-function)
      2. ADC from `gcloud auth application-default login` (user identity, requires owner/editor)
      3. GOOGLE_APPLICATION_CREDENTIALS — only honored if its project matches PROJECT_ID

    The third rule prevents accidental cross-project auth (e.g. Mamaearth BQ
    service account leaking into noted-function Veo calls).
    """
    global _client
    if _client is not None:
        return _client

    from google import genai
    import json as _json

    veo_creds = os.environ.get("VEO_CREDENTIALS_PATH")
    if veo_creds and Path(veo_creds).exists():
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = veo_creds
    else:
        # Inspect any existing GOOGLE_APPLICATION_CREDENTIALS — drop if cross-project
        gac = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
        if gac and Path(gac).exists():
            try:
                sa_project = _json.loads(Path(gac).read_text()).get("project_id")
                if sa_project and sa_project != PROJECT_ID:
                    print(f"[veo_client] dropping GOOGLE_APPLICATION_CREDENTIALS "
                          f"(project {sa_project!r} != {PROJECT_ID!r}); falling back to ADC")
                    os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
            except Exception:
                pass

    _client = genai.Client(vertexai=True, project=PROJECT_ID, location=LOCATION)
    return _client


def generate_video(
    prompt: str,
    out_path: str,
    duration_seconds: int = 4,
    aspect_ratio: str = "9:16",
    image_path: Optional[str] = None,
    model: str = DEFAULT_MODEL,
    poll_interval: int = 15,
    timeout_sec: int = 600,
) -> dict:
    """Generate one video clip via Veo.

    Args:
        prompt: text shot description (concrete, filmable)
        out_path: where to save the .mp4
        duration_seconds: 4-8 typical for Veo (per-shot, not full ad)
        aspect_ratio: '9:16' for Reels/Shorts, '16:9' for landscape
        image_path: optional path to a reference image for image-to-video
        model: Veo model id

    Returns dict with: ok, model, duration, out_path, error?
    """
    from google.genai import types

    # Budget guard — fail before submitting if this call would push 24h
    # spend over the cap. Override per-run with VEO_BUDGET_CAP_USD or
    # CLI flag in build_ad.py. Set to 0 to disable.
    est_cost = estimate_cost_usd(model, duration_seconds)
    cap = DEFAULT_BUDGET_CAP_USD
    if cap > 0:
        recent_total, recent_n = _read_recent_spend()
        if recent_total + est_cost > cap:
            msg = (f"VEO budget guard: would exceed ${cap:.2f}/{BUDGET_WINDOW_HOURS:.0f}h "
                   f"(recent spend ${recent_total:.2f} over {recent_n} calls + this call ${est_cost:.2f}). "
                   f"Bump VEO_BUDGET_CAP_USD or set to 0 to disable.")
            print(f"[veo_client] {msg}")
            return {"ok": False, "error": "budget_cap_exceeded", "model": model,
                    "estimated_cost_usd": est_cost, "recent_spend_usd": recent_total}

    client = _get_client()
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    cfg_kwargs = dict(
        aspect_ratio=aspect_ratio,
        number_of_videos=1,
        duration_seconds=duration_seconds,
        person_generation="allow_adult",   # required for ads featuring people
    )

    extra = {}
    if image_path:
        with open(image_path, "rb") as f:
            extra["image"] = types.Image(image_bytes=f.read(), mime_type="image/png")

    try:
        operation = client.models.generate_videos(
            model=model,
            prompt=prompt,
            config=types.GenerateVideosConfig(**cfg_kwargs),
            **extra,
        )
    except Exception as e:
        # Log even failed submits — we still got billed for some attempted
        # SDK error cases, and the ledger should reflect attempted spend.
        _record_spend({
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "model": model, "duration_seconds": duration_seconds,
            "estimated_cost_usd": 0.0, "ok": False, "error": f"submit_failed: {e}",
            "out_path": str(out_path),
        })
        return {"ok": False, "error": f"submit_failed: {e}", "model": model}

    # Poll until complete
    start = time.time()
    while not operation.done:
        if time.time() - start > timeout_sec:
            return {"ok": False, "error": "timeout", "model": model}
        time.sleep(poll_interval)
        operation = client.operations.get(operation)

    if operation.error:
        return {"ok": False, "error": str(operation.error), "model": model}

    result = operation.result
    if not result or not result.generated_videos:
        return {"ok": False, "error": "no_videos_in_result", "model": model}

    video = result.generated_videos[0].video
    # video has .video_bytes when returned inline
    if hasattr(video, "video_bytes") and video.video_bytes:
        out.write_bytes(video.video_bytes)
    elif hasattr(video, "uri") and video.uri:
        # Cloud Storage URI; download
        from urllib.request import urlretrieve
        urlretrieve(video.uri, str(out))
    else:
        return {"ok": False, "error": "unexpected_video_payload", "model": model}

    elapsed = round(time.time() - start, 1)
    _record_spend({
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "model": model,
        "duration_seconds": duration_seconds,
        "aspect_ratio": aspect_ratio,
        "estimated_cost_usd": est_cost,
        "ok": True,
        "out_path": str(out),
        "size_bytes": out.stat().st_size,
        "elapsed_sec": elapsed,
    })
    return {
        "ok": True,
        "model": model,
        "duration_seconds": duration_seconds,
        "aspect_ratio": aspect_ratio,
        "out_path": str(out),
        "size_bytes": out.stat().st_size,
        "elapsed_sec": elapsed,
        "estimated_cost_usd": est_cost,
    }
