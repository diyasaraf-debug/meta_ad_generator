"""
REAL multimodal video analysis of competitor ads using Gemini 2.5 Pro.

For each downloaded mp4 in data/competitor_videos/, uploads to Gemini and
extracts a rich creative profile: category, intent, protagonist, scene,
hook timing, voice, music, sound design, cuts, copy structure, script
timing, production register.

Idempotent — skips ads already analyzed (cached in output JSON).

Run:
  venv/bin/python3 2_competitors/analyze_creative.py [--limit 100]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
ADS_PATH = ROOT / "data" / "competitor_ads.json"
VIDEOS_DIR = ROOT / "data" / "competitor_videos"
OUT_PATH = ROOT / "data" / "competitor_creative_analysis.json"

sys.path.insert(0, str(ROOT))
from common.vertex_client import get_vertex_client


SYSTEM = (
    "You are a senior performance creative strategist analyzing competitor "
    "Meta ads from Indian D2C skincare/haircare brands. You extract OBJECTIVE "
    "creative features from each video — what's actually on screen and in the "
    "audio, not your opinion. Reply ONLY with the JSON object — no markdown, "
    "no prose."
)

ANALYSIS_PROMPT = """\
Analyze this 15-30 second Indian D2C ad video. Extract ALL of the following
features by watching the video AND listening to the audio. Return strict JSON.

Brand: {brand}
Hook text (from copy): {hook}
Days running: {days_running}

JSON schema (return EXACTLY this shape, fill every field):
{{
  "category": "<one of: skincare-acne | skincare-pigmentation | skincare-anti-aging | skincare-sensitive | skincare-hydration | sunscreen | haircare-oily | haircare-dry | haircare-damage | haircare-fall | makeup | bodycare | mens-grooming | baby-care | other>",
  "intent": "<one of: awareness | conversion | retention | promo-driven | educational | brand-anthem>",
  "duration_seconds": <number>,

  "protagonist": {{
    "present": <bool>,
    "count_on_screen": <int>,
    "demographic": "<e.g. 'female 25-30'>",
    "ethnicity_signal": "<south asian | mixed | east asian | unclear>",
    "tone": "<real-person UGC | model | celebrity | influencer | brand-spokesperson | none>"
  }},

  "scene": {{
    "primary_setting": "<bathroom | bedroom | living-room | kitchen | outdoor | studio | retail | abstract>",
    "lighting": "<warm-natural | cool-clinical | studio-key | outdoor-daylight | mixed>",
    "color_palette": "<warm-earth | cool-clinical | vibrant-pop | muted-luxe | high-contrast>"
  }},

  "hook": {{
    "first_3s_description": "<concrete: what we see and hear in seconds 0-3>",
    "composition": "<face-closeup | full-body | product-shot | text-only | demo-action | split-screen>",
    "lands_within_1.5s": <bool>
  }},

  "voice": {{
    "present": <bool>,
    "gender": "<female | male | mixed | none>",
    "accent": "<indian-english | hindi | hindi-english-mix | english-neutral | other | none>",
    "energy": "<whispered | calm | conversational | excited | dramatic | none>",
    "tone": "<friendly | authoritative | confessional | playful | clinical | none>"
  }},

  "music": {{
    "present": <bool>,
    "genre": "<bollywood | indie-pop | electronic-upbeat | acoustic | trap-hip-hop | corporate-pop | none>",
    "energy": "<low | medium | high | none>",
    "key_moments_seconds": [<list of seconds where music shifts/drops/changes — empty list if none>]
  }},

  "sound_design": {{
    "sfx_present": <bool>,
    "sfx_examples": ["<list specific SFX you hear: whoosh, scoop, chime, etc.>"],
    "asmr_quality": <bool>
  }},

  "cuts": {{
    "total_count": <int — how many distinct visual cuts in the video>,
    "cuts_per_15s": <float>,
    "style": "<hard-cut | crossfade | jump-cut | continuous-single-shot | match-cut>"
  }},

  "copy_structure": "<problem-solution | mythbust | before-after-testimonial | step-by-step-demo | listicle-tip | brand-anthem | promo-discount-led | curiosity-question>",

  "script_timing": {{
    "hook_lands_at_seconds": <number>,
    "reveal_or_solution_at_seconds": <number>,
    "cta_at_seconds": <number — when the call-to-action appears, can be -1 if none>
  }},

  "text_overlays": {{
    "present": <bool>,
    "style": "<bold-caption | lower-third | typography-art | minimal | none>",
    "approx_word_count_total": <int>
  }},

  "production_register": "<ugc-selfie | influencer-handheld | studio-polished | brand-anthem | tutorial-vertical>",

  "winning_signals": "<one sentence on what specifically makes this likely effective for its category and audience>"
}}

Be objective. No opinions. If something is unclear from the video, put 'unknown'.
"""


def analyze_video(client, video_path: Path, ad: dict) -> dict:
    """Upload video to Gemini, analyze, return JSON dict."""
    from google.genai import types

    # Read video bytes (Vertex AI inline accepts up to ~20MB; our ads are ~5-10MB)
    video_bytes = video_path.read_bytes()
    if len(video_bytes) > 19_000_000:
        return {"_error": f"video too large for inline ({len(video_bytes)/1e6:.1f}MB)"}

    prompt = ANALYSIS_PROMPT.format(
        brand=ad.get("brand", ""),
        hook=(ad.get("hook") or "")[:200],
        days_running=ad.get("days_running", "unknown"),
    )

    contents = [
        types.Content(
            role="user",
            parts=[
                types.Part.from_bytes(data=video_bytes, mime_type="video/mp4"),
                types.Part.from_text(text=prompt),
            ],
        ),
    ]

    try:
        response = client.models.generate_content(
            model="gemini-2.5-pro",
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM,
                response_mime_type="application/json",
                temperature=0.2,
            ),
        )
    except Exception as e:
        return {"_error": f"{type(e).__name__}: {e}"[:300]}

    text = getattr(response, "text", "") or ""
    if not text:
        return {"_error": "empty_response"}
    try:
        return json.loads(text)
    except Exception as e:
        return {"_error": f"parse: {e}", "_raw": text[:300]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=100)
    args = ap.parse_args()

    if not ADS_PATH.exists():
        sys.exit(f"{ADS_PATH} missing")
    ads = json.loads(ADS_PATH.read_text())
    ads_by_id = {a.get("library_id"): a for a in ads if a.get("library_id")}

    # Find downloaded videos
    video_files = sorted(VIDEOS_DIR.glob("*.mp4"))
    if not video_files:
        sys.exit(f"No videos in {VIDEOS_DIR} — run download_long_runners.py first")

    # Idempotency — load existing analysis
    existing = {}
    if OUT_PATH.exists():
        try:
            for record in json.loads(OUT_PATH.read_text()):
                if record.get("library_id"):
                    existing[record["library_id"]] = record
        except Exception:
            pass

    print(f"Found {len(video_files)} downloaded videos. {len(existing)} already analyzed.")

    client = get_vertex_client()
    out = list(existing.values())
    new_count = 0
    for i, vf in enumerate(video_files[: args.limit]):
        lib_id = vf.stem
        if lib_id in existing:
            continue
        ad = ads_by_id.get(lib_id)
        if not ad:
            print(f"  [{i+1}] {lib_id}: no metadata — skipping")
            continue

        print(f"  [{i+1}/{min(len(video_files), args.limit)}] analyzing {ad['brand']} ({ad.get('days_running','?')}d) · {vf.name} ({vf.stat().st_size/1e6:.1f}MB)")
        analysis = analyze_video(client, vf, ad)
        record = {
            "library_id": lib_id,
            "brand": ad.get("brand"),
            "days_running": ad.get("days_running"),
            "hook": ad.get("hook"),
            "format": ad.get("format"),
            "video_path": str(vf),
            "creative_analysis": analysis,
        }
        out.append(record)
        new_count += 1

        if "_error" in analysis:
            print(f"    ⚠ {analysis['_error']}")
        else:
            cat = analysis.get("category", "?")
            intent = analysis.get("intent", "?")
            print(f"    → {cat} × {intent}")

        # Incremental save every 5
        if new_count % 5 == 0:
            OUT_PATH.write_text(json.dumps(out, indent=2, ensure_ascii=False))

        time.sleep(0.5)

    OUT_PATH.write_text(json.dumps(out, indent=2, ensure_ascii=False))
    n_ok = sum(1 for r in out if "_error" not in r.get("creative_analysis", {}))
    print(f"\n✅ {n_ok}/{len(out)} successfully analyzed")
    print(f"Saved → {OUT_PATH}")


if __name__ == "__main__":
    main()
