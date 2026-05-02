import io
import json
import os
import sys
import urllib.request

_genai_import_error = None
try:
    import google.generativeai as genai
    from google.oauth2 import service_account as sa
except Exception as exc:  # pragma: no cover - optional dependency
    genai = None
    sa = None
    _genai_import_error = exc

_gcs_import_error = None
try:
    from google.cloud import storage as gcs_storage
except Exception as exc:  # pragma: no cover - optional dependency
    gcs_storage = None
    _gcs_import_error = exc

_pil_import_error = None
try:
    from PIL import Image as PILImage
except Exception as exc:  # pragma: no cover - optional dependency
    PILImage = None
    _pil_import_error = exc


GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.1-pro-preview")
GEMINI_FLASH_MODEL = os.environ.get("GEMINI_FLASH_MODEL", "gemini-2.5-flash")
SERVICE_ACCOUNT_PATH = os.environ.get(
    "GOOGLE_APPLICATION_CREDENTIALS",
    "/Users/diyasaraf/Downloads/gso-dashboard-creds.json",
)
_SCOPES = ["https://www.googleapis.com/auth/generative-language"]
_configured = False


def _emit(payload):
    sys.stdout.write(json.dumps(payload))
    sys.stdout.flush()


def _configure():
    global _configured

    if _configured:
      return

    if genai is None or sa is None:
        raise RuntimeError(f"google.generativeai unavailable: {_genai_import_error}")

    credentials = sa.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_PATH,
        scopes=_SCOPES,
    )
    genai.configure(credentials=credentials)
    _configured = True


def _fetch_image(url, timeout=15):
    if PILImage is None:
        raise RuntimeError(f"Pillow unavailable: {_pil_import_error}")
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        data = resp.read()
    return PILImage.open(io.BytesIO(data))


def generate(payload):
    _configure()

    prompt = payload.get("prompt", "")
    system = payload.get("system", "")
    prefer_flash = bool(payload.get("prefer_flash", False))
    response_mime_type = payload.get("response_mime_type")
    response_schema = payload.get("response_schema")
    image_urls = payload.get("image_urls") or []
    image_paths = payload.get("image_paths") or []   # local image files
    model_name = payload.get("model") or (GEMINI_FLASH_MODEL if prefer_flash else GEMINI_MODEL)

    generation_config = {}
    if response_mime_type:
        generation_config["response_mime_type"] = response_mime_type
    if response_schema:
        generation_config["response_schema"] = response_schema

    model = genai.GenerativeModel(
        model_name=model_name,
        system_instruction=system or None,
        generation_config=generation_config or None,
    )

    request_options = {"timeout": int(payload.get("timeout_sec", 90))}
    try:
        if image_urls or image_paths:
            parts = []
            for url in image_urls:
                try:
                    parts.append(_fetch_image(url))
                except Exception as exc:
                    return {"ok": False, "error": f"Failed to fetch image {url}: {exc}"}
            for p in image_paths:
                try:
                    if PILImage is None:
                        raise RuntimeError(f"Pillow unavailable: {_pil_import_error}")
                    parts.append(PILImage.open(p))
                except Exception as exc:
                    return {"ok": False, "error": f"Failed to load image {p}: {exc}"}
            parts.append(prompt)
            response = model.generate_content(parts, request_options=request_options)
        else:
            response = model.generate_content(prompt, request_options=request_options)
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300], "model": model_name, "text": ""}

    text = getattr(response, "text", None)
    if not text and getattr(response, "candidates", None):
        parts = response.candidates[0].content.parts
        text = "".join(getattr(part, "text", "") for part in parts)

    return {
        "ok": True,
        "model": model_name,
        "text": text or "",
    }


def main():
    raw = sys.stdin.read().strip()
    payload = json.loads(raw) if raw else {}

    try:
        result = generate(payload)
        _emit(result)
    except Exception as exc:  # pragma: no cover - runtime fallback
        _emit(
            {
                "ok": False,
                "error": str(exc),
                "genai_import_error": str(_genai_import_error) if _genai_import_error else None,
                "gcs_import_error": str(_gcs_import_error) if _gcs_import_error else None,
                "service_account_path": SERVICE_ACCOUNT_PATH,
            }
        )


if __name__ == "__main__":
    main()
