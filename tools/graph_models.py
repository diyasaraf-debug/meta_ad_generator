from __future__ import annotations

import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parent.parent
TRIBE_DIR = ROOT / "data" / "tribe_predictions"
EXECUTIONS_PATH = ROOT / "data" / "execution_variants.json"
LEGACY_EXECUTIONS_PATH = ROOT / "data" / "angles.json"
ROI_PATH = ROOT / "data" / "roi_mask_fsaverage5.npz"
GRAPH_MODEL_DIR = ROOT / "data" / "graph_models"
COMPETITOR_EVENT_LOG_DIR = ROOT / "data" / "competitor_event_logs"
COMPETITOR_ANALYSIS_PATH = ROOT / "data" / "competitor_creative_analysis.json"

METRIC_DEFS = {
    "attention": {
        "label": "Attention",
        "color": "#2563eb",
        "proxy_key": "attention_proxy",
        "tribe_key": "attention_capture",
        "blurb": "Did they look? Did the scroll break in the first 2s?",
    },
    "emotion": {
        "label": "Emotional response",
        "color": "#7c3aed",
        "proxy_key": "emotional_arousal_proxy",
        "tribe_key": "emotional_response",
        "blurb": "Did they feel something — arousal, valence, gut reaction?",
    },
    "memory": {
        "label": "Memory",
        "color": "#16a34a",
        "proxy_key": "memory_proxy",
        "tribe_key": "memory_encoding",
        "blurb": "Will they remember the brand / product after the scroll?",
    },
    "intent": {
        "label": "Buying intent",
        "color": "#ea580c",
        "proxy_key": "intent_proxy",
        "tribe_key": "behavioral_intent",
        "blurb": "Did it move them toward action — search, save, purchase?",
    },
    "composite": {
        "label": "Composite",
        "color": "#1e293b",
        "blurb": "Weighted blend of Attention, Memory, Buying intent, Emotional response. Composite weights are heuristic, not learned.",
    },
}

# Scalar-only dimensions (no per-second timeline today; Create tab surfaces
# them as gauges / badges from profile.json). Keep here so the dashboard
# adapter and Create panel share one source of metric truth.
SCALAR_DIMENSIONS = {
    "clarity": {
        "label": "Clarity",
        "tribe_key": "cognitive_fluency",
        "blurb": "Was the ad easy to follow, or did the brain have to work too hard?",
    },
    "resonance": {
        "label": "Resonance",
        "tribe_key": "contextual_fit",
        "blurb": "Did it fit this audience (India) and platform (Reels)? Voice clarity, face reward, music–emotion match.",
    },
    "gut": {
        "label": "Gut reaction",
        "tribe_key": "pre_reflexive",
        "blurb": "First-second instant impression — pre-thought, pre-judgment.",
    },
}

# Composite = weighted mean of the four base metrics. Weights chosen for marketer
# legibility: attention dominates because it gates everything; intent is the
# closest neural proxy for purchase signal; memory carries brand recall; emotion
# rounds out arousal/valence. Document this in the dashboard so it's not opaque.
COMPOSITE_WEIGHTS = {"attention": 0.35, "memory": 0.30, "intent": 0.25, "emotion": 0.10}

TARGET_TIMELINE_POINTS = 76

CATEGORY_KEYWORDS = {
    "acne": "skincare-acne",
    "pimple": "skincare-acne",
    "oil": "sunscreen",
    "sun": "sunscreen",
    "spf": "sunscreen",
    "pigment": "skincare-pigmentation",
    "hydrat": "skincare-hydration",
    "sensitive": "skincare-sensitive",
    "hair": "haircare-damage",
    "curl": "haircare-damage",
    "fall": "haircare-fall",
}


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def load_execution_variants() -> list[dict]:
    if EXECUTIONS_PATH.exists():
        return load_json(EXECUTIONS_PATH, [])
    if LEGACY_EXECUTIONS_PATH.exists():
        return load_json(LEGACY_EXECUTIONS_PATH, [])
    return []


def load_competitor_analysis() -> list[dict]:
    return load_json(COMPETITOR_ANALYSIS_PATH, [])


def load_roi() -> dict[str, np.ndarray]:
    f = np.load(ROI_PATH)
    return {k: f[k] for k in f.files}


def mean_at(preds: np.ndarray, t: int, idx: np.ndarray) -> float:
    return float(preds[t, idx].mean())


def std_at(preds: np.ndarray, t: int, idx: np.ndarray) -> float:
    return float(preds[t, idx].std())


def max_at(preds: np.ndarray, t: int, idx: np.ndarray) -> float:
    return float(preds[t, idx].max())


def build_second_proxies(preds: np.ndarray, roi: dict[str, np.ndarray]) -> list[dict[str, float]]:
    rows = []
    for t in range(preds.shape[0]):
        attention = (
            0.5 * max_at(preds, t, roi["visual"]) +
            0.3 * mean_at(preds, t, roi["salience"]) +
            0.2 * std_at(preds, t, roi["auditory"])
        )
        emotional_arousal = 0.5 * (
            std_at(preds, t, roi["amygdala"]) + std_at(preds, t, roi["insula"])
        )
        memory = (
            0.55 * mean_at(preds, t, roi["hippocampus"]) +
            0.25 * mean_at(preds, t, roi["temporal"]) +
            0.20 * (-std_at(preds, t, roi["fpn"]))
        )
        intent = (
            0.45 * mean_at(preds, t, roi["striatum"]) +
            0.35 * mean_at(preds, t, roi["premotor"]) +
            0.20 * mean_at(preds, t, roi["mpfc"])
        )
        rows.append({
            "attention_proxy": attention,
            "emotional_arousal_proxy": emotional_arousal,
            "memory_proxy": memory,
            "intent_proxy": intent,
        })
    return rows


def normalize_series(values: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=float)
    median = float(np.median(values))
    q1 = float(np.percentile(values, 25))
    q3 = float(np.percentile(values, 75))
    spread = max((q3 - q1) / 1.35, float(values.std()), 1e-6)
    normalized = 50.0 + 15.0 * ((values - median) / spread)
    return np.clip(normalized, 0.0, 100.0)


def interpolate_series(times: np.ndarray, values: np.ndarray, target_points: int = TARGET_TIMELINE_POINTS) -> tuple[np.ndarray, np.ndarray]:
    target_times = np.linspace(0.0, 15.0, target_points)
    interp_values = np.interp(target_times, times, values)
    return target_times, interp_values


def infer_driver(text: str) -> str:
    """Identify the most prominent CO-OCCURRING creative element in the event
    text. This is keyword matching on the event log — not learned causal
    inference. The dashboard surfaces these as 'co-occurring at this beat',
    never as 'driver'. Add new keyword groups here as the event-log vocabulary
    grows."""
    lower = text.lower()
    if "close-up" in lower or "close up" in lower:
        return "close-up framing"
    if "texture" in lower or "skin" in lower:
        return "texture realism"
    if "mirror" in lower:
        return "mirror routine cue"
    if "product" in lower or "tube" in lower:
        return "product clarity"
    if "motion" in lower or "push-in" in lower or "handheld" in lower:
        return "camera motion"
    if "overlay" in lower or "caption" in lower:
        return "copy emphasis"
    return "scene composition"


def infer_category_from_id(ad_id: str) -> str:
    lower = ad_id.lower()
    for token, category in CATEGORY_KEYWORDS.items():
        if token in lower:
            return category
    return "unknown"


def estimate_modality_contributions(event: dict) -> dict[str, int]:
    visual = 55
    audio = 15
    text = 30

    visual_text = " ".join([
        event.get("what_happened", ""),
        event.get("creative_driver", ""),
    ]).lower()
    if any(token in visual_text for token in ["close-up", "close up", "texture", "skin", "product", "mirror", "motion", "handheld"]):
        visual += 20
    if event.get("voiceover"):
        text += 10
    if event.get("overlay"):
        text += 10
    audio_text = " ".join([
        event.get("audio_hint", ""),
        event.get("what_happened", ""),
    ]).lower()
    if any(token in audio_text for token in ["music", "sfx", "chime", "beat", "sound", "audio"]):
        audio += 20

    total = max(visual + audio + text, 1)
    return {
        "visual": int(round((visual / total) * 100)),
        "audio": int(round((audio / total) * 100)),
        "text": int(round((text / total) * 100)),
    }


def suggest_fix(metric_key: str, driver: str, event_text: str = "") -> str:
    """Return a plain-English hint about what *competitor winners* do at this
    kind of moment. These are static templates — NOT learned from your cohort
    yet. Phase 6a (Gemini Vision over the actual frame + cohort comparison)
    replaces these wholesale. Until then, keep the copy marketer-readable
    rather than jargon."""
    text = f"{driver} {event_text}".lower()
    if metric_key == "attention":
        if "static" in text:
            return "Top competitor ads in this category usually have something MOVING here — a cut, push-in, or visual change."
        if "product" in text:
            return "Top competitor ads tend to show the product clearly here, not after."
        return "Top competitor ads at this point usually have a sharp visual change or strong on-screen text."
    if metric_key == "emotion":
        if "texture" in text or "skin" in text:
            return "Emotional response peaks when the camera holds tight on the face or skin — closer crop, longer hold."
        if "mirror" in text:
            return "Mirror / routine moments lift emotion when the face is the subject, not the mirror."
        return "Emotion climbs when a human face holds the frame, not when the product does."
    if metric_key == "memory":
        if "product" in text:
            return "Memory wins when the product is shown clearly more than once — same shot type, repeated."
        return "The most-remembered ads anchor on ONE repeated proof shot, not many different ones."
    if metric_key == "intent":
        if "overlay" in text or "caption" in text:
            return "Intent rises when the offer is concrete on screen — price, discount, or a clear next step."
        return "In the last 4 seconds, ads with explicit reward or action language tend to win on intent."
    return "Tighten what's happening at this beat — clarify what the viewer should see or hear."


def build_execution_events(execution: dict) -> list[dict]:
    overlays = execution.get("text_overlays") or []
    voice_lines = execution.get("voiceover_script") or []
    events = []
    for shot in execution.get("shot_prompts") or []:
        t_start = float(shot.get("t_start", 0))
        t_end = float(shot.get("t_end", t_start + 1))
        overlay = next(
            (ov.get("text", "") for ov in overlays if float(ov.get("t_start", -1)) <= t_start < float(ov.get("t_end", -1))),
            "",
        )
        voice = next(
            (vo.get("line", "") for vo in voice_lines if float(vo.get("t_start", -1)) <= t_start < float(vo.get("t_end", -1))),
            "",
        )
        shot_text = shot.get("shot", "")
        events.append({
            "t_start": t_start,
            "t_end": t_end,
            "what_happened": shot_text,
            "overlay": overlay,
            "voiceover": voice,
            "creative_driver": infer_driver(" ".join([shot_text, overlay, voice])),
            "why_it_worked": "Co-occurring with this beat — descriptive, not causal.",
        })
    return events


def build_competitor_events(stem: str) -> list[dict]:
    path = COMPETITOR_EVENT_LOG_DIR / f"{stem}.json"
    rows = load_json(path, [])
    if not isinstance(rows, list):
        return []
    out = []
    for row in rows:
        t = float(row.get("t", 0))
        shot = row.get("shot", {})
        audio = row.get("audio", {})
        overlay = row.get("text_overlay", "")
        voice = row.get("voiceover_words", "")
        descriptor = " | ".join(filter(None, [
            f"{shot.get('framing', '')} {shot.get('angle', '')}".strip(),
            overlay[:80],
            voice[:80],
            audio.get("sfx", ""),
        ]))
        out.append({
            "t_start": t,
            "t_end": t + 1.0,
            "what_happened": descriptor,
            "overlay": overlay,
            "voiceover": voice,
            "audio_hint": " ".join(filter(None, [audio.get("music_event", ""), audio.get("music_energy", ""), audio.get("sfx", "")])),
            "creative_driver": infer_driver(descriptor),
            "why_it_worked": "Co-occurring with this beat — descriptive, not causal.",
        })
    return out


def event_for_time(events: list[dict], t: float) -> dict:
    for event in events:
        if float(event.get("t_start", 0)) <= t <= float(event.get("t_end", 0)):
            return event
    if not events:
        return {
            "what_happened": "",
            "overlay": "",
            "voiceover": "",
            "creative_driver": "",
            "why_it_worked": "",
        }
    return events[min(range(len(events)), key=lambda i: abs(float(events[i].get("t_start", 0)) - t))]


def nearest_timeline_row(timeline: list[dict], t: float) -> dict:
    if not timeline:
        return {}
    return min(timeline, key=lambda row: abs(float(row.get("t", 0)) - t))


def pick_extrema(times: np.ndarray, values: np.ndarray, events: list[dict], kind: str, metric_key: str, n: int = 3) -> list[dict]:
    chosen = []
    used_times: list[float] = []
    ranked = np.argsort(values)
    ranked = ranked[::-1] if kind == "peak" else ranked
    for idx in ranked:
        t = float(times[idx])
        if any(abs(t - other) < 1.25 for other in used_times):
            continue
        used_times.append(t)
        event = event_for_time(events, t)
        value = float(values[idx])
        chosen.append({
            "t": round(t, 2),
            "value": round(value, 1),
            "delta_vs_baseline": round(value - 50.0, 1),
            "what_happened": event.get("what_happened", ""),
            "creative_driver": event.get("creative_driver", ""),
            "why_it_worked": event.get("why_it_worked", ""),
            "suggested_fix": suggest_fix(metric_key, event.get("creative_driver", ""), event.get("what_happened", "")),
            "overlay": event.get("overlay", ""),
            "voiceover": event.get("voiceover", ""),
            "modality_contributions": estimate_modality_contributions(event),
        })
        if len(chosen) >= n:
            break
    return chosen


def build_timeline_records(times: np.ndarray, series: dict[str, np.ndarray], events: list[dict]) -> list[dict]:
    rows = []
    for i, t in enumerate(times):
        event = event_for_time(events, float(t))
        row = {
            "t": round(float(t), 2),
            "baseline": 50.0,
            "what_happened": event.get("what_happened", ""),
            "overlay": event.get("overlay", ""),
            "voiceover": event.get("voiceover", ""),
            "audio_hint": event.get("audio_hint", ""),
            "creative_driver": event.get("creative_driver", ""),
            "why_it_worked": event.get("why_it_worked", ""),
            "suggested_fix": suggest_fix("attention", event.get("creative_driver", ""), event.get("what_happened", "")),
            "modality_contributions": estimate_modality_contributions(event),
        }
        for key in METRIC_DEFS:
            row[key] = round(float(series[key][i]), 2)
        rows.append(row)
    return rows


def execution_index() -> dict[str, dict]:
    rows = load_execution_variants()
    return {row.get("angle_id"): row for row in rows if row.get("angle_id")}


def competitor_analysis_index() -> dict[str, dict]:
    rows = load_competitor_analysis()
    out = {}
    for row in rows:
        library_id = str(row.get("library_id") or "").strip()
        if library_id:
            out[library_id] = row
    return out


def profile_dirs() -> list[Path]:
    if not TRIBE_DIR.exists():
        return []
    return sorted([p for p in TRIBE_DIR.iterdir() if p.is_dir() and (p / "preds.npy").exists()])


def list_graphable_ads() -> list[dict]:
    executions = execution_index()
    competitor_index = competitor_analysis_index()
    out = []
    for directory in profile_dirs():
        ad_id = directory.name
        execution = executions.get(ad_id, {})
        kind = "competitor" if ad_id.isdigit() else "our_ad"
        competitor_row = competitor_index.get(ad_id, {})
        competitor_category = competitor_row.get("creative_analysis", {}).get("category", "")
        category = execution.get("primary_category") or competitor_category or infer_category_from_id(ad_id)
        label = execution.get("hook") or competitor_row.get("hook") or ad_id
        out.append({
            "ad_id": ad_id,
            "kind": kind,
            "label": f"{label} · {category} · {'competitor' if kind == 'competitor' else 'our ad'}",
            "category": category,
            "core_theme": execution.get("core_theme", ""),
            "preds_path": str((directory / "preds.npy").resolve()),
            "profile_path": str((directory / "profile.json").resolve()),
        })
    return out


def competitor_average_series(
    anchor_model: dict,
    metric_key: str,
    compare_pool: list[dict] | None = None,
) -> dict | None:
    """Average competitor curves in the same category (excluding the anchor).

    Returns {points, n, member_ids} so the UI can disclose cohort size honestly.
    With n=1 the 'average' is just that one ad — surface that. None means no
    eligible cohort members exist; UI should hide the compare line entirely."""
    pool = compare_pool or list_graphable_ads()
    candidates = []
    for row in pool:
        if row["ad_id"] == anchor_model["ad_id"]:
            continue
        if row.get("kind") != "competitor":
            continue
        if anchor_model.get("category") not in ("", "unknown") and row.get("category") != anchor_model.get("category"):
            continue
        model = build_graph_model(row["ad_id"], include_averages=False)
        if not model.get("timeline"):
            continue
        candidates.append(model)
    if not candidates:
        return None
    values = []
    for i in range(len(anchor_model["timeline"])):
        values.append(float(np.mean([m["timeline"][i][metric_key] for m in candidates])))
    return {
        "points": values,
        "n": len(candidates),
        "memberIds": [m["ad_id"] for m in candidates],
    }


def compare_models(primary: dict, secondary: dict, metric_key: str) -> dict:
    primary_timeline = primary.get("timeline", [])
    secondary_timeline = secondary.get("timeline", [])
    n = min(len(primary_timeline), len(secondary_timeline))
    gap_series = []
    for i in range(n):
        t = float(primary_timeline[i]["t"])
        primary_value = float(primary_timeline[i][metric_key])
        secondary_value = float(secondary_timeline[i][metric_key])
        gap = round(primary_value - secondary_value, 2)
        gap_series.append({
            "t": round(t, 2),
            "primary": round(primary_value, 2),
            "secondary": round(secondary_value, 2),
            "gap": gap,
            "primary_event": primary_timeline[i].get("what_happened", ""),
            "secondary_event": secondary_timeline[i].get("what_happened", ""),
        })
    strongest_win = max(gap_series, key=lambda row: row["gap"]) if gap_series else None
    strongest_gap = min(gap_series, key=lambda row: row["gap"]) if gap_series else None
    return {
        "gap_series": gap_series,
        "strongest_win": strongest_win,
        "strongest_gap": strongest_gap,
    }


def build_graph_model(ad_id: str, refresh: bool = False, include_averages: bool = True) -> dict:
    cache_path = GRAPH_MODEL_DIR / f"{ad_id}.json"
    if cache_path.exists() and not refresh:
        return load_json(cache_path, {})

    directory = TRIBE_DIR / ad_id
    preds_path = directory / "preds.npy"
    profile_path = directory / "profile.json"
    if not preds_path.exists():
        raise FileNotFoundError(f"Missing preds for {ad_id}")

    execution = execution_index().get(ad_id, {})
    competitor_row = competitor_analysis_index().get(ad_id, {})
    competitor_category = competitor_row.get("creative_analysis", {}).get("category", "")
    preds = np.load(preds_path)
    roi = load_roi()
    second_proxies = build_second_proxies(preds, roi)
    raw_times = np.linspace(0.0, 15.0, len(second_proxies))

    normalized_series = {}
    target_times = None
    for metric, cfg in METRIC_DEFS.items():
        proxy_key = cfg.get("proxy_key")
        if not proxy_key:
            continue  # composite is derived after the base metrics
        raw_values = np.array([row[proxy_key] for row in second_proxies], dtype=float)
        normalized = normalize_series(raw_values)
        target_times, interp_values = interpolate_series(raw_times, normalized)
        normalized_series[metric] = interp_values

    composite = np.zeros(len(target_times))
    for base_metric, weight in COMPOSITE_WEIGHTS.items():
        composite += weight * normalized_series[base_metric]
    normalized_series["composite"] = np.clip(composite, 0.0, 100.0)

    if execution:
        events = build_execution_events(execution)
    else:
        events = build_competitor_events(ad_id)

    timeline = build_timeline_records(target_times, normalized_series, events)
    summaries = {}
    for metric in METRIC_DEFS:
        peak_rows = pick_extrema(target_times, normalized_series[metric], events, "peak", metric)
        dip_rows = pick_extrema(target_times, normalized_series[metric], events, "dip", metric)
        summaries[metric] = {
            "peaks": peak_rows,
            "dips": dip_rows,
        }

    model = {
        "ad_id": ad_id,
        "kind": "competitor" if ad_id.isdigit() else "our_ad",
        "category": execution.get("primary_category") or competitor_category or infer_category_from_id(ad_id),
        "core_theme": execution.get("core_theme", ""),
        "label": execution.get("hook") or competitor_row.get("hook") or ad_id,
        "baseline": 50.0,
        "timeline": timeline,
        "events": events,
        "summaries": summaries,
        "profile": load_json(profile_path, {}),
        "preds_path": str(preds_path.resolve()),
        "profile_path": str(profile_path.resolve()) if profile_path.exists() else None,
        "confidence_label": "directional signal only",
        "competitor_average": {},
    }

    if include_averages:
        for metric_key in METRIC_DEFS:
            avg = competitor_average_series(model, metric_key)
            if avg:
                model["competitor_average"][metric_key] = avg

    GRAPH_MODEL_DIR.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(model, indent=2, ensure_ascii=False))
    return model
