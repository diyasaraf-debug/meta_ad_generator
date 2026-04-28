"""
Vertex AI Veo client (mirrors the auth pattern of gemini_client.py).

Calls Veo 3.1 Lite/Fast on Vertex AI for text-to-video and image-to-video.
Reuses the same service account at GOOGLE_APPLICATION_CREDENTIALS
(/Users/diyasaraf/Downloads/gso-dashboard-creds.json by default).

Costs are billed to your GCP project ($300 free trial credits cover
~400 videos at 15s × $0.05/sec Lite, or ~85 videos at Fast).
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Optional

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
    """Lazy-init the google-genai client with Vertex AI + service account auth."""
    global _client
    if _client is not None:
        return _client

    from google import genai

    # google-genai uses ADC. Set the env var if not already.
    if not os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = SERVICE_ACCOUNT_PATH
    if not Path(os.environ["GOOGLE_APPLICATION_CREDENTIALS"]).exists():
        raise FileNotFoundError(
            f"Service account JSON not found at {os.environ['GOOGLE_APPLICATION_CREDENTIALS']}. "
            "Set GOOGLE_APPLICATION_CREDENTIALS env var to your key file."
        )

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

    return {
        "ok": True,
        "model": model,
        "duration_seconds": duration_seconds,
        "aspect_ratio": aspect_ratio,
        "out_path": str(out),
        "size_bytes": out.stat().st_size,
        "elapsed_sec": round(time.time() - start, 1),
    }
