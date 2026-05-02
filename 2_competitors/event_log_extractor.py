"""
Per-second event log extractor — runs after creative analysis.

For each downloaded video, asks Gemini 2.5 Pro to produce a SECOND-by-SECOND
event log:
  - what's on screen (visual description)
  - what's spoken (verbatim word-by-word voiceover transcript)
  - text overlays (when appearing/leaving)
  - cuts/transitions (timestamp + style)
  - music events (drops, key changes, energy shifts)
  - sound effects (whoosh, scoop, etc.)

Output: data/competitor_event_logs/<library_id>.json

This per-second log is what we correlate against TRIBE's per-second response
curves to find: "attention spikes when [word] is spoken at [t]" or
"memory_encoding rises when [shot type] appears at [t]".

Run:
  venv/bin/python3 2_competitors/event_log_extractor.py [--limit 10]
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
OUT_DIR = ROOT / "data" / "competitor_event_logs"

sys.path.insert(0, str(ROOT))
from common.vertex_client import get_vertex_client


SYSTEM = (
    "You are a senior film director analyzing reference Indian D2C ads frame by frame. "
    "Your job is to extract EVERY cinematographic and sound design choice that another "
    "director would need to replicate the shot. Watch the video AND listen to the audio. "
    "Be objective — describe what's actually there, not your opinion. Output ONLY a JSON "
    "array, no prose, no markdown. Every field must be filled — never use 'unknown' if "
    "you can describe what you see, even approximately."
)

EVENT_LOG_PROMPT = """\
Brand: {brand} | Hook: {hook}
Days running (proxy for performance): {days_running}

Produce a per-second director-grade JSON event log from t=0 to end-of-video.

Schema (return STRICT JSON ARRAY — every second has all fields):
[
  {{
    "t": 0,

    "voiceover_words":   "<verbatim words spoken this second; '' if silence>",
    "text_overlay":      "<exact text appearing on screen this second; '' if none>",

    "shot": {{
      "subject":         "<what's on screen: 'face', 'hand-with-product', 'product-bottle', 'liquid-texture', 'two-people', 'split-screen', 'text-only', 'abstract'>",
      "framing":         "<extreme-close-up | close-up | medium-close-up | medium | wide | extreme-wide>",
      "angle":           "<eye-level | low-angle | high-angle | overhead-birds-eye | dutch-tilt | over-shoulder>",
      "lens_feel":       "<wide-distorted | standard | telephoto-compressed | macro>",
      "depth_of_field":  "<deep-focus | medium | shallow-bokeh | razor-focus>",
      "camera_movement": "<static | handheld-drift | push-in | pull-out | pan-left | pan-right | dolly | whip-pan | rack-focus>",
      "background":      "<plain-white | bathroom-styled | bedroom-styled | clean-product-set | abstract-bokeh | studio-seamless | outdoor>"
    }},

    "lighting": {{
      "direction":       "<key-from-left | key-from-right | front-on | top-down | backlit | ring-light | natural-window>",
      "quality":         "<hard | soft | diffused | bounced>",
      "color_temp":      "<warm-amber | neutral | cool-blue | tinted-pink | high-contrast>"
    }},

    "subject_detail": {{
      "expression":      "<frustrated | curious | confident | excited | relieved | satisfied | neutral | n/a>",
      "demographic":     "<e.g. 'female 25-30', 'female 40s', 'male 30-35', 'n/a'>",
      "ethnicity":       "<south-asian | mixed | unclear | n/a>",
      "skin_visible":    "<face-closeup | hand | both | n/a>"
    }},

    "product_detail": {{
      "on_screen":       <bool>,
      "form":            "<bottle | tube | jar | sachet | liquid-mid-air | liquid-on-skin | n/a>",
      "color":           "<e.g. 'pink-bottle', 'white-cream', 'beige-liquid', 'clear-gel', 'n/a'>",
      "texture":         "<thick-paste | creamy | runny-liquid | gel | foam | mist | n/a>",
      "handling":        "<held-confident | being-squeezed | being-applied | held-by-cap | n/a>",
      "surface":         "<back-of-hand | cheek | finger-tip | glass-surface | mid-air | n/a>"
    }},

    "transitions": {{
      "cut_at_start":    <bool>,
      "cut_style":       "<hard | soft-fade | match-cut | whip-pan-transition | none>"
    }},

    "audio": {{
      "music_event":     "<drop | key-change | bass-hit | volume-swell | sustain | silent>",
      "music_energy":    "<low | medium | high | silent>",
      "music_instruments": "<comma-separated: 'drums, bass, synth, vocals, ambient'>",
      "sfx":             "<comma-separated: 'whoosh, scoop, chime, squelch, click'>",
      "voice_energy":    "<whispered | calm | conversational | excited | dramatic | n/a>"
    }}
  }}
]

Rules:
- Director-grade specificity: another filmmaker should be able to recreate the shot from your description.
- For product shots, capture texture/color/handling — the squeeze speed matters as much as the bottle being there.
- For face shots, capture lighting DIRECTION (which side does the key light come from?).
- Use 'n/a' only when truly not applicable (e.g. demographic when no person is on screen).
- Music fields should track CHANGE — flag drops/swells/key changes when they happen.
- Return ONLY the JSON array, nothing else.
"""


def extract_event_log(client, video_path: Path, ad: dict) -> list:
    from google.genai import types

    video_bytes = video_path.read_bytes()
    if len(video_bytes) > 19_000_000:
        return [{"_error": f"video too large ({len(video_bytes)/1e6:.1f}MB)"}]

    prompt = EVENT_LOG_PROMPT.format(
        brand=ad.get("brand", ""),
        hook=(ad.get("hook") or "")[:200],
        days_running=ad.get("days_running", "?"),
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
                temperature=0.1,
            ),
        )
    except Exception as e:
        return [{"_error": f"{type(e).__name__}: {e}"[:300]}]

    text = getattr(response, "text", "") or ""
    try:
        events = json.loads(text)
        if not isinstance(events, list):
            return [{"_error": "non_list_response", "raw": text[:300]}]
        return events
    except Exception as e:
        return [{"_error": f"parse: {e}", "raw": text[:300]}]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--video-dir", default=str(VIDEOS_DIR),
                    help="dir containing mp4s (defaults to competitor_videos)")
    args = ap.parse_args()

    if not ADS_PATH.exists():
        sys.exit(f"{ADS_PATH} missing")
    ads = json.loads(ADS_PATH.read_text())
    ads_by_id = {a.get("library_id"): a for a in ads if a.get("library_id")}

    video_files = sorted(Path(args.video_dir).glob("*.mp4"))[: args.limit]
    if not video_files:
        sys.exit(f"No videos in {args.video_dir}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    client = get_vertex_client()

    print(f"Extracting per-second event logs for {len(video_files)} videos ...")
    for i, vf in enumerate(video_files):
        out_path = OUT_DIR / f"{vf.stem}.json"
        if out_path.exists():
            print(f"  [{i+1}/{len(video_files)}] {vf.stem} — already extracted, skip")
            continue
        ad = ads_by_id.get(vf.stem, {"brand": "unknown"})
        print(f"  [{i+1}/{len(video_files)}] {ad.get('brand','?')} | {vf.name} ({vf.stat().st_size/1e6:.1f}MB)")
        events = extract_event_log(client, vf, ad)
        if events and "_error" in events[0]:
            print(f"    ⚠ {events[0]['_error']}")
        else:
            print(f"    → {len(events)} per-second entries")
        out_path.write_text(json.dumps(events, indent=2, ensure_ascii=False))
        time.sleep(0.5)

    print(f"\n✅ Saved event logs to {OUT_DIR}")


if __name__ == "__main__":
    main()
