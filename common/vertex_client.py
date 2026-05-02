"""
Shared Vertex AI client init for Gemini / Imagen / Veo callers.

Replaces the 4 copy-pasted `get_client()` functions in:
  2_competitors/analyze_creative.py
  2_competitors/event_log_extractor.py
  5_production/generate_portrait.py
  5_production/veo_client.py

The cross-project credential dance: when GOOGLE_APPLICATION_CREDENTIALS points
at a service account whose project_id differs from the active Vertex project
(e.g. mamaearth SA but TRIBE infra on noted-function), drop the SA env var so
the client falls back to ADC (gcloud user creds) which can target any project
the user has access to.
"""

from __future__ import annotations

import json
import os
from pathlib import Path


def get_vertex_client(project: str | None = None, location: str | None = None):
    """Return a google.genai.Client configured for Vertex AI.

    Args:
        project:  GCP project_id. Defaults to env var GCP_PROJECT_ID.
        location: Vertex region. Defaults to env var VERTEX_LOCATION (us-central1).
    """
    from google import genai

    project = project or os.environ.get("GCP_PROJECT_ID", "noted-function-453615-h6")
    location = location or os.environ.get("VERTEX_LOCATION", "us-central1")

    gac = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if gac and Path(gac).exists():
        try:
            sa_project = json.loads(Path(gac).read_text()).get("project_id")
            if sa_project and sa_project != project:
                os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
        except Exception:
            pass

    return genai.Client(vertexai=True, project=project, location=location)
