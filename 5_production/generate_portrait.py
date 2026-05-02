"""
Generate ONE reference portrait of a consistent Indian-woman protagonist.
This portrait is then passed to Veo's image-to-video for every shot in the same ad,
so the same face appears across all 4 shots (no character drift between cuts).

Uses Imagen 3 on Vertex AI — same auth as Veo (gcloud ADC).

Usage:
  venv/bin/python3 5_production/generate_portrait.py
  # → data/protagonist_portraits/aanya_28_mumbai.png

Re-run with --slug different-name to make a different protagonist.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from common.vertex_client import get_vertex_client

DEFAULT_PROMPT = (
    "Photorealistic portrait of a 28-year-old Indian woman, warm brown skin, "
    "natural everyday look with minimal makeup, slightly imperfect skin texture "
    "(real pores, light blemishes), soft natural smile, dark wavy hair tied back. "
    "Cosy bathroom setting with warm window light from the left, subtle bokeh "
    "(blurred lamp visible). iPhone selfie aesthetic, vertical 9:16 framing, "
    "shoulders up. Not a model, looks like a real person — relatable, friendly, "
    "approachable. Soft natural skin glow without heavy retouching."
)


def generate_portrait(prompt: str, out_path: str, model: str = "imagen-3.0-generate-002") -> dict:
    from google.genai import types
    client = get_vertex_client()

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    print(f"Generating portrait via {model} ...")
    try:
        response = client.models.generate_images(
            model=model,
            prompt=prompt,
            config=types.GenerateImagesConfig(
                number_of_images=1,
                aspect_ratio="9:16",
                person_generation="allow_adult",
                safety_filter_level="block_few",
            ),
        )
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"[:300]}

    if not response.generated_images:
        return {"ok": False, "error": "no_images_in_result"}

    img = response.generated_images[0]
    if hasattr(img, "image") and hasattr(img.image, "image_bytes"):
        out.write_bytes(img.image.image_bytes)
    else:
        return {"ok": False, "error": "unexpected_image_payload"}

    return {"ok": True, "out_path": str(out), "size_bytes": out.stat().st_size}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug", default="aanya-28-mumbai", help="filename slug")
    ap.add_argument("--prompt", default=DEFAULT_PROMPT)
    ap.add_argument("--model", default="imagen-3.0-generate-002")
    args = ap.parse_args()

    out_path = f"data/protagonist_portraits/{args.slug}.png"
    res = generate_portrait(args.prompt, out_path, model=args.model)
    print(res)
    if res.get("ok"):
        print(f"\n✅ Use this portrait as Veo's image input for character consistency:")
        print(f"   {out_path}")


if __name__ == "__main__":
    main()
