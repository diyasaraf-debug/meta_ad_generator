"""
Dashboard data adapter — produces data/dashboard.json matching the TRIBE.*
contract consumed by the JSX prototype (Discover / Analyze / Create / Approve).

Reads existing pipeline outputs and emits one JSON file the dashboard can load.
No LLM calls, no GCP — pure data transform. Theme enrichment (depth/why/pain/
keyPhrases) happens in a later Gemini pass; this adapter emits placeholders so
the prototype renders end-to-end on real data today.

Run:
  venv/bin/python3 tools/dashboard_data.py
"""

from __future__ import annotations

import json
import math
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from graph_models import (  # noqa: E402
    METRIC_DEFS,
    SCALAR_DIMENSIONS,
    TARGET_TIMELINE_POINTS,
    build_graph_model,
    infer_category_from_id,
    profile_dirs,
)
from category_intelligence import build_category_summaries  # noqa: E402

ROOT = Path(__file__).parent.parent
DATA = ROOT / "data"

INSIGHTS_PATH = DATA / "insights.json"
COMPETITOR_ADS_PATH = DATA / "competitor_ads.json"
COMPETITOR_ANALYSIS_PATH = DATA / "competitor_creative_analysis.json"
COMPETITOR_EVENT_LOG_DIR = DATA / "competitor_event_logs"
GRAPH_MODEL_DIR = DATA / "graph_models"
PEAK_EXPLANATIONS_PATH = DATA / "peak_explanations.json"
PEAK_FRAMES_DIR = DATA / "peak_frames"
OUT_PATH = DATA / "dashboard.json"

THEME_TOP_SUBPAINS = 5
THEME_TOP_QUOTES = 6
THEME_TOP_KEYPHRASES = 5

# Theme category derivation: regex tokens → category. Keep in sync with
# graph_models.CATEGORY_KEYWORDS but mapped to the marketer-facing buckets the
# Discover tab uses (Skincare / Haircare / Bodycare).
THEME_CATEGORY_RULES = [
    (r"hair|curl|frizz|scalp|dandruff|shampoo", "Haircare"),
    (r"sun|spf|tan|pigment|acne|pimple|hydrat|sensitive|skin|pore|oil|shine|glow", "Skincare"),
    (r"body|stretch|odor|sweat|deodor|bath|soap", "Bodycare"),
]

# Product-type derivation — finer-grained than category. Order matters: more
# specific rules first so 'oily face wash' resolves to Face wash, not Sunscreen.
# This is a keyword heuristic on the core_theme string. Step 3 will replace it
# with a Gemini-derived, product-portfolio-aware mapping.
PRODUCT_TYPE_RULES = [
    (r"sun|spf|tan(?!nin)", "Sunscreen"),
    (r"acne|pimple|breakout|zit", "Acne treatment"),
    (r"pigment|dark.?spot|melasma|patch", "Pigmentation serum"),
    (r"oily.*(?:skin|face)|shine|sebum", "Face wash"),
    (r"face.?wash|cleans(?!ing oil)|wash.*face", "Face wash"),
    (r"hydrat|dehydrat|dry.*skin|moistur|cream", "Moisturizer"),
    (r"\bserum\b", "Serum"),
    (r"toner", "Toner"),
    (r"sheet.?mask|face.?mask", "Face mask"),
    (r"sensitive|red.*skin|rosacea|barrier", "Barrier cream"),
    (r"lip.*balm|chapped", "Lip balm"),
    (r"eye.*cream|dark.?circle", "Eye cream"),
    (r"hair.*fall|hair.?loss|thinning", "Hair oil"),
    (r"curl|frizz|texture.*hair", "Hair serum"),
    (r"hair.*damage|breakage|split.?end", "Hair mask"),
    (r"scalp|dandruff", "Shampoo"),
    (r"shampoo", "Shampoo"),
    (r"conditioner", "Conditioner"),
    (r"hair.?colou?r|grey.*hair", "Hair colour"),
    (r"hair", "Haircare"),  # generic hair theme → parent (avoid forcing 'Hair oil')
    (r"body.?lotion|stretch.?mark", "Body lotion"),
    (r"body.?wash|bath", "Body wash"),
    (r"deodor|sweat|odor", "Deodorant"),
    (r"shav", "Shave"),
    (r"body", "Body care"),
    (r"skin|face|pore", "Skincare"),  # generic skin theme → parent
]


def derive_product_type(core_theme: str, sub_pain_voices: list[str] = None) -> str:
    """Derive product type from core_theme. Fall through to sub-pain text only
    when core_theme yields no match — sub-pains are noisy and leak keywords."""
    text = (core_theme or "").lower()
    for pattern, label in PRODUCT_TYPE_RULES:
        if re.search(pattern, text):
            return label
    # Fallback: peek at first sub-pain only (less noise than concatenating many)
    first = (sub_pain_voices or [""])[0].lower()[:300]
    for pattern, label in PRODUCT_TYPE_RULES:
        if re.search(pattern, first):
            return label
    return "Other"

# Stop-words for keyPhrases TF-IDF. Tight list; not exhaustive.
STOPWORDS = set(
    "a an and are as at be by for from have has had i in is it its my of on or so that the to "
    "with you your we us am are was were been being do does did doing this these those these "
    "but if then there here when where why how all any both each few more most some such no nor "
    "not only own same than too very can will just don should now me my myself yourself he she "
    "they them their what which who whom me really also like get got going go able way still "
    "thing things skin hair feel face try used use using need help".split()
)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


# ─── METRICS ──────────────────────────────────────────────────────────────────

def build_metrics() -> list[dict]:
    return [
        {
            "id": k,
            "label": cfg["label"],
            "color": cfg["color"],
            "blurb": cfg.get("blurb", ""),
            "kind": "timeline",
        }
        for k, cfg in METRIC_DEFS.items()
    ]


def build_scalar_dimensions() -> list[dict]:
    return [
        {
            "id": k,
            "label": cfg["label"],
            "blurb": cfg.get("blurb", ""),
            "tribeKey": cfg.get("tribe_key", k),
            "kind": "scalar",
        }
        for k, cfg in SCALAR_DIMENSIONS.items()
    ]


# ─── THEMES ───────────────────────────────────────────────────────────────────

def derive_theme_category(core_theme: str) -> str:
    text = (core_theme or "").lower()
    for pattern, label in THEME_CATEGORY_RULES:
        if re.search(pattern, text):
            return label
    return "Skincare"  # Honasa portfolio is skin-heavy; safe default


def derive_keyphrases(sub_pains: list[dict], top_n: int = THEME_TOP_KEYPHRASES) -> list[str]:
    """TF on raw_themes inside the theme's sub_pains. Cheap and deterministic."""
    counts: Counter[str] = Counter()
    for sp in sub_pains:
        for raw in sp.get("raw_themes", []):
            for token in re.split(r"[^a-zA-Z]+", str(raw).lower()):
                if len(token) >= 4 and token not in STOPWORDS:
                    counts[token] += 1
    return [tok for tok, _ in counts.most_common(top_n)]


def flatten_quotes(sub_pains: list[dict], top_n: int = THEME_TOP_QUOTES) -> list[dict]:
    """Pull the top-N most-upvoted sample quotes across all sub_pains.

    sample_quotes in the source are bare strings; subreddit + upvotes aren't
    persisted per quote yet (Layer 1 should record those alongside the quote).
    For now we surface the quote text and a placeholder source. The dashboard
    falls back gracefully when sub/upvotes are empty."""
    candidates: list[dict] = []
    for sp in sub_pains:
        for q in sp.get("sample_quotes", []):
            if not q:
                continue
            candidates.append({"text": str(q).strip(), "sub": "", "upvotes": 0})
    # Dedupe by first 100 chars; keep order which roughly tracks upvote rank
    # within each sub-pain in the current insight_mining output.
    seen: set[str] = set()
    out: list[dict] = []
    for c in candidates:
        key = c["text"][:100]
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
        if len(out) >= top_n:
            break
    return out


def build_themes() -> list[dict]:
    raw = load_json(INSIGHTS_PATH, [])
    if not isinstance(raw, list):
        return []
    last_mined_at = None
    if INSIGHTS_PATH.exists():
        last_mined_at = datetime.fromtimestamp(INSIGHTS_PATH.stat().st_mtime, tz=timezone.utc).isoformat().replace("+00:00", "Z")

    themes = []
    for t in raw:
        sub_pains_raw = t.get("sub_pains", []) or []
        sub_pains_sorted = sorted(sub_pains_raw, key=lambda sp: -int(sp.get("cluster_size", 0)))
        top_subpains = [
            {
                "id": sp.get("sub_pain_id", ""),
                "voice": sp.get("user_voice", ""),
                "size": int(sp.get("cluster_size", 0)),
            }
            for sp in sub_pains_sorted[:THEME_TOP_SUBPAINS]
        ]
        cluster_total = sum(int(sp.get("cluster_size", 0)) for sp in sub_pains_raw)
        # pain placeholder = highest-cluster sub-pain user voice
        pain_placeholder = top_subpains[0]["voice"] if top_subpains else ""
        sub_voices = [sp.get("user_voice", "") for sp in sub_pains_raw[:8]]
        themes.append({
            "id": t.get("theme_id", ""),
            "core": t.get("core_theme", ""),
            "pain": pain_placeholder,         # Step 3: Gemini-rewrite into theme-level 1-liner
            "why": "",                         # Step 3: Gemini explanation
            "category": derive_theme_category(t.get("core_theme", "")),
            "productType": derive_product_type(t.get("core_theme", ""), sub_voices),
            "frequency": float(t.get("frequency_score", 0.0)),
            "units": int(t.get("total_units", 0)),
            "clusterSize": cluster_total,
            "subreddits": t.get("subreddits", []) or [],
            "lastMinedAt": last_mined_at,
            "depth": {                         # Step 3: Gemini fills these
                "physical": "",
                "emotional": "",
                "sensory": "",
                "social": "",
            },
            "subPains": top_subpains,
            "subPainsTotal": len(sub_pains_raw),
            "quotes": flatten_quotes(sub_pains_raw),
            "products": t.get("matched_products", []) or [],
            "keyPhrases": derive_keyphrases(sub_pains_raw),
            "status": "pending",               # Step 6: read from theme_decisions.jsonl
            "_enrichmentStatus": "raw",        # flips to "enriched" once Step 3 runs
        })
    return themes


# ─── COMPETITORS ──────────────────────────────────────────────────────────────

def synthesize_title(brand: str, ca: dict) -> str:
    """When competitor_ads has no title field, build one from creative_analysis.

    Format: "<brand> — <copy_structure> · <primary_setting>" so it reads as a
    short descriptor without re-stating the hook (which renders separately).
    """
    cs = (ca.get("copy_structure") or "").replace("-", " ")
    setting = (ca.get("scene", {}) or {}).get("primary_setting", "")
    bits = [brand]
    if cs:
        bits.append(cs)
    if setting:
        bits.append(setting)
    return " · ".join(bits)


def graph_model_for(ad_id: str) -> dict | None:
    cache = GRAPH_MODEL_DIR / f"{ad_id}.json"
    if cache.exists():
        return load_json(cache, None)
    if (DATA / "tribe_predictions" / ad_id / "preds.npy").exists():
        return build_graph_model(ad_id, refresh=False, include_averages=True)
    return None


# Peak/dip explanations (frame + Gemini Vision rephrase) live in
# data/peak_explanations.json keyed by "<ad_id>::<metric>::<kind>::<t>".
# When dashboard_data builds, we attach the explanation onto each summary row
# so the JSX renders Gemini's plain-English narrative instead of the static
# suggest_fix() template.
def load_peak_explanations() -> dict:
    return load_json(PEAK_EXPLANATIONS_PATH, {}) or {}


def attach_peak_explanations(ad_id: str, summaries: dict, explanations: dict) -> dict:
    """Mutate summaries in-place so each peak/dip row carries a `vision`
    sub-object: { what_actually_happened, why_likely, cohort_note, frame_url }.
    Returns summaries (mutated) for convenience. Skipped silently when no
    cached explanation exists for a row."""
    if not summaries:
        return summaries
    for metric_key, block in summaries.items():
        for kind in ("peaks", "dips"):
            for row in (block.get(kind) or []):
                t = float(row.get("t", 0))
                key = f"{ad_id}::{metric_key}::{kind[:-1]}::{t:.2f}"
                explanation = explanations.get(key)
                if explanation and "_error" not in explanation:
                    frame_filename = (
                        f"{ad_id}__{metric_key}__{kind[:-1]}__{t:05.2f}.jpg"
                    )
                    frame_path = PEAK_FRAMES_DIR / frame_filename
                    row["vision"] = {
                        "what_actually_happened": explanation.get("what_actually_happened", ""),
                        "why_likely": explanation.get("why_likely", ""),
                        "cohort_note": explanation.get("cohort_note", ""),
                        "frame_path": str(frame_path.relative_to(DATA.parent)) if frame_path.exists() else None,
                    }
    return summaries


def event_log_for(ad_id: str) -> list[dict] | None:
    p = COMPETITOR_EVENT_LOG_DIR / f"{ad_id}.json"
    if not p.exists():
        return None
    return load_json(p, None)


def build_competitor(ad: dict, analysis_index: dict, explanations: dict | None = None) -> dict | None:
    library_id = str(ad.get("library_id") or "").strip()
    if not library_id:
        return None
    ca_row = analysis_index.get(library_id, {})
    ca = ca_row.get("creative_analysis", {}) if isinstance(ca_row, dict) else {}
    gm = graph_model_for(library_id)
    has_event_log = (COMPETITOR_EVENT_LOG_DIR / f"{library_id}.json").exists()
    curves = None
    timeline = None
    summaries = None
    competitor_average = None
    if gm:
        timeline = gm.get("timeline", [])
        curves = {m: [round(row[m], 2) for row in timeline] for m in METRIC_DEFS}
        summaries = gm.get("summaries", {})
        competitor_average = gm.get("competitor_average", {}) or None
        if explanations:
            attach_peak_explanations(library_id, summaries, explanations)
    category = ca.get("category") or infer_category_from_id(library_id) or "unknown"
    return {
        "id": library_id,
        "brand": ad.get("brand", ""),
        "title": synthesize_title(ad.get("brand", ""), ca) or library_id,
        "hook": ad.get("hook", ""),
        "thumb": ad.get("video_poster") or ad.get("image_url") or "",
        "length": ca.get("duration_seconds") or 15,
        "daysRunning": int(ad.get("days_running", 0) or 0),
        "category": category,
        "format": ad.get("format", ""),
        "active": bool(ad.get("active", False)),
        "videoUrl": ad.get("video_url", ""),
        "tribeStatus": "scored" if curves else ("event-logged" if has_event_log else "metadata-only"),
        "curves": curves,                  # null when no TRIBE preds
        "summaries": summaries,            # peaks/dips per metric
        "competitorAverage": competitor_average,
        "timeline": timeline,              # full per-row records (76) when scored
        "profile": gm.get("profile") if gm else None,   # raw 7-dim TRIBE profile
    }


def build_competitors() -> list[dict]:
    """Build the competitor list for the dashboard, deduping near-identical
    creatives. Meta Ads Library often exposes the same creative under several
    library_ids (different a/b targeting cells). For analysis purposes we keep
    one canonical member per (brand, hook[:80]) family and surface the count
    of sibling library_ids on that record.

    Preference inside a family:
      1. ad with TRIBE preds   (richest signal)
      2. ad with event log     (next-richest)
      3. longest daysRunning   (proxy for proven creative)
    """
    ads = load_json(COMPETITOR_ADS_PATH, []) or []
    analyses = load_json(COMPETITOR_ANALYSIS_PATH, []) or []
    analysis_index = {str(a.get("library_id") or "").strip(): a for a in analyses if a.get("library_id")}

    relevant_ids = set(analysis_index.keys())
    for p in COMPETITOR_EVENT_LOG_DIR.glob("*.json"):
        relevant_ids.add(p.stem)
    for d in profile_dirs():
        if d.name.isdigit():
            relevant_ids.add(d.name)

    # First pass: dedupe by library_id (the same lid sometimes appears more
    # than once in competitor_ads.json with different brand spellings).
    # Within a duplicate set we keep the entry with the longest brand string
    # — proxy for "most complete metadata".
    by_lid: dict[str, dict] = {}
    for ad in ads:
        lid = str(ad.get("library_id") or "").strip()
        if not lid or lid not in relevant_ids:
            continue
        existing = by_lid.get(lid)
        if existing is None or len(ad.get("brand", "")) > len(existing.get("brand", "")):
            by_lid[lid] = ad

    explanations = load_peak_explanations()

    candidates = []
    for ad in by_lid.values():
        row = build_competitor(ad, analysis_index, explanations)
        if row:
            candidates.append(row)

    # Group by (brand, hook[:80])
    families: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in candidates:
        brand = (row.get("brand") or "").strip().lower()
        hook = (row.get("hook") or "").strip()[:80].lower()
        families[(brand, hook)].append(row)

    def rank(row):
        # Lower is better
        if row.get("tribeStatus") == "scored":
            return (0, -row.get("daysRunning", 0))
        if row.get("tribeStatus") == "event-logged":
            return (1, -row.get("daysRunning", 0))
        return (2, -row.get("daysRunning", 0))

    out = []
    for (brand, hook), members in families.items():
        members.sort(key=rank)
        canonical = members[0]
        sibling_ids = [m["id"] for m in members[1:]]
        canonical["familySize"] = len(members)
        canonical["familySiblingIds"] = sibling_ids
        out.append(canonical)
    # Stable order: by daysRunning desc within tribeStatus tier
    out.sort(key=rank)
    return out


# ─── OUR ADS ──────────────────────────────────────────────────────────────────

def build_our_ads() -> list[dict]:
    out = []
    explanations = load_peak_explanations()
    for d in profile_dirs():
        ad_id = d.name
        if ad_id.isdigit():
            continue  # competitor — handled above
        gm = graph_model_for(ad_id)
        if not gm:
            continue
        timeline = gm.get("timeline", [])
        summaries = gm.get("summaries", {})
        if explanations:
            attach_peak_explanations(ad_id, summaries, explanations)

        # Resolve video file location — generated_ads/ first, then test_clips/
        video_candidates = [
            DATA / "generated_ads" / f"{ad_id}.mp4",
            DATA / "test_clips" / f"{ad_id}.mp4",
        ]
        video_rel = next(
            (str(p.relative_to(DATA.parent)) for p in video_candidates if p.exists()),
            "",
        )

        out.append({
            "id": ad_id,
            "version": "v1",
            "generatedAt": datetime.fromtimestamp(d.stat().st_mtime, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
            "category": gm.get("category", "unknown"),
            "label": gm.get("label", ad_id),
            "coreTheme": gm.get("core_theme", ""),
            "videoPath": video_rel,
            "curves": {m: [round(row[m], 2) for row in timeline] for m in METRIC_DEFS},
            "timeline": timeline,
            "summaries": summaries,
            "competitorAverage": gm.get("competitor_average", {}) or None,
            "profile": gm.get("profile"),   # raw 7-dim TRIBE profile + diagnostic_flags
            "recommendation": None,   # Step 5 fills these
            "nextMove": None,
            "strengths": [],
            "weaknesses": [],
        })
    return out


# ─── CATEGORY AVERAGES ───────────────────────────────────────────────────────

def build_category_averages(competitors: list[dict]) -> dict:
    """For each category, average competitor curves across all members that have
    TRIBE preds. With only 1 sunscreen competitor today, this is essentially
    that competitor's curve for sunscreen, and missing for every other category.
    Once 4 more sunscreen ads are TRIBE-scored, this becomes a real cohort.
    """
    by_category: dict[str, list[dict]] = defaultdict(list)
    for c in competitors:
        if c.get("curves") and c.get("category"):
            by_category[c["category"]].append(c)
    out = {}
    for cat, members in by_category.items():
        out[cat] = {
            "n": len(members),
            "memberIds": [m["id"] for m in members],
            "curves": {
                metric: [
                    round(sum(m["curves"][metric][i] for m in members) / len(members), 2)
                    for i in range(TARGET_TIMELINE_POINTS)
                ]
                for metric in METRIC_DEFS
            },
        }
    return out


# ─── PATTERNS ────────────────────────────────────────────────────────────────

_LIFT_PREFIX = re.compile(r"^([0-9.]+%[^—]*?)\s*—\s*", re.UNICODE)


def split_label_note(s: str) -> tuple[str, str]:
    """Split 'NN% (vs MM% baseline → K× lift) — protagonist demographic: ...' into
    (label, note). Note carries the evidence/lift; label is the marketer-facing
    pattern. If no separator, fall back to whole string as label."""
    m = _LIFT_PREFIX.match(s)
    if m:
        note = m.group(1).strip()
        label = s[m.end():].strip()
        return label, note
    return s.strip(), ""


def wilson_ci(p_hat: float, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson 95% CI for a proportion. Honest range when n is small."""
    if n <= 0:
        return (0.0, 0.0)
    denom = 1 + (z * z) / n
    centre = p_hat + (z * z) / (2 * n)
    half = z * math.sqrt((p_hat * (1 - p_hat) + (z * z) / (4 * n)) / n)
    return ((centre - half) / denom, (centre + half) / denom)


def to_pattern(idx: int, prefix: str, raw: str, n_ads: int) -> dict:
    """Parse a pattern bullet into {id, label, note, n, ci, flag}.

    The bullets coming out of category_intelligence look like
    'NN% (vs MM% baseline → K× lift) — protagonist demographic: ...'.
    We attach a Wilson 95% CI on the NN% — wide CIs surface the small-sample
    problem instead of hiding it behind a point estimate. Buckets with n<10
    are flagged 'exploratory' so the UI can render them muted.
    """
    label, note = split_label_note(raw)
    pct = re.match(r"([0-9.]+)%", note or "")
    p_hat = float(pct.group(1)) / 100.0 if pct else None
    ci = None
    if p_hat is not None and n_ads > 0:
        lo, hi = wilson_ci(p_hat, n_ads)
        ci = {"lo": round(lo * 100, 1), "hi": round(hi * 100, 1)}
    flag = "exploratory" if n_ads < 10 else "directional"
    return {
        "id": f"{prefix}-{idx:02d}",
        "label": label,
        "note": note,
        "n": n_ads,
        "ci95": ci,
        "flag": flag,
    }


def build_patterns_by_category() -> dict:
    summaries = build_category_summaries()
    out = {}
    for s in summaries:
        cat = s.get("category", "unknown")
        n = int(s.get("n_ads", 0))
        out[cat] = {
            "works": [to_pattern(i, "w", x, n) for i, x in enumerate(s.get("what_works", []) or [])],
            "hurts": [],  # Step 4: derive from negative-lift signals
            "exceptions": [to_pattern(i, "e", x, n) for i, x in enumerate(s.get("exceptions", []) or [])],
            "examples": s.get("example_signals", []) or [],
            "nAds": n,
            "nGraphBacked": s.get("n_graph_backed_ads", 0),
            "intentDistribution": s.get("intent_distribution", {}) or {},
            "dominantPatterns": s.get("dominant_patterns", {}) or {},
            "flag": "exploratory" if n < 10 else "directional",
        }
    return out


# ─── ASSEMBLE ────────────────────────────────────────────────────────────────

def build_dashboard() -> dict:
    competitors = build_competitors()
    our_ads = build_our_ads()
    n_tribe_scored_competitors = sum(1 for c in competitors if c["tribeStatus"] == "scored")
    return {
        "schemaVersion": 1,
        "generatedAt": now_iso(),
        "timelinePoints": TARGET_TIMELINE_POINTS,
        "duration": 15,
        "baseline": 50,
        "compositeWeights": {"attention": 0.35, "memory": 0.30, "intent": 0.25, "emotion": 0.10},
        "confidenceLabel": "directional signal only",
        "methodology": {
            "headline": "Directional signal only — TRIBE is uncalibrated.",
            "details": [
                "TRIBE v2 predicts neural activity (BOLD on a cortical mesh). It has not been calibrated against business outcomes (CTR / hook retention / recall) for this brand.",
                "Per-second metric proxies (attention/emotion/memory/intent) are weighted means of ROI activations. Weights are heuristic, not learned.",
                "Subcortical regions (amygdala/hippocampus/striatum) are approximated by the nearest cortical-surface vertices. This is a spatial proxy, not direct measurement.",
                "Composite metric = 0.35·attention + 0.30·memory + 0.25·intent + 0.10·emotion. Weights are chosen for marketer legibility, not learned from outcomes.",
                "Hover labels read 'co-occurring with this beat' rather than 'driver' because co-occurrence ≠ causation. Treat patterns as directional, not prescriptive.",
                "Pattern lift bullets carry Wilson 95% CIs and are flagged 'exploratory' below n=10.",
            ],
        },
        "tribeCoverage": {
            "competitors": {
                "scored": n_tribe_scored_competitors,
                "eventLogged": sum(1 for c in competitors if c["tribeStatus"] == "event-logged"),
                "metadataOnly": sum(1 for c in competitors if c["tribeStatus"] == "metadata-only"),
                "total": len(competitors),
            },
            "ourAds": len(our_ads),
        },
        "METRICS": build_metrics(),
        "SCALAR_DIMENSIONS": build_scalar_dimensions(),
        "THEMES": build_themes(),
        "COMPETITORS": competitors,
        "OUR_ADS": our_ads,
        "CATEGORY_AVG_BY_CATEGORY": build_category_averages(competitors),
        "PATTERNS_BY_CATEGORY": build_patterns_by_category(),
    }


def main():
    t0 = time.time()
    payload = build_dashboard()
    OUT_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    dt = time.time() - t0
    print(f"✅ wrote {OUT_PATH.relative_to(ROOT)} in {dt:.2f}s")
    print(f"   {len(payload['THEMES'])} themes, "
          f"{len(payload['COMPETITORS'])} competitors "
          f"({sum(1 for c in payload['COMPETITORS'] if c['tribeStatus']=='scored')} TRIBE-scored), "
          f"{len(payload['OUR_ADS'])} our ads, "
          f"{len(payload['CATEGORY_AVG_BY_CATEGORY'])} category avgs, "
          f"{len(payload['PATTERNS_BY_CATEGORY'])} pattern buckets")


if __name__ == "__main__":
    main()
