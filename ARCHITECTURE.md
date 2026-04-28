# Insight-to-Video Engine — Revised Architecture
**Date:** 2026-04-28  
**Status:** Pre-build critique + implementation plan

---

## What Changed From the Original Spec

Three corrections emerged from analysis:

1. **TRIBE v2 is legitimate** — Meta's fMRI prediction model trained on 700+ volunteers, takes visual/audio/text input, outputs predicted neural activation. Not a rebranded text embedder. My initial "neuroscience theater" critique was wrong.

2. **TRIBE's integration point in the spec was wrong** — The spec scores *text creative briefs* with TRIBE. TRIBE needs *visuals*. The integration belongs at Layer 3.5 (storyboard scoring), not inside the ROI text formula.

3. **ArtCraft is a GUI desktop app** — Rust-based, not an automatable pipeline node. It's a human creative tool for scene blocking, 3D compositing, and mannequin posing. Valuable, but only at the human-in-loop stage.

---

## What the Original Spec Got Right

- 4-layer architecture concept is sound
- Pain mining from real Reddit signals (not synthetic data)
- TRIBE as a neural scoring differentiator — if local inference works, this is a real edge
- Structured scene graph over raw text prompts — correct instinct
- Human review before generation — correct gate placement
- UGC authenticity filters (grain, handheld stabilization) — right aesthetic direction

---

## What the Original Spec Got Wrong

### 1. TRIBE integration point
```
WRONG:  text creative brief → TRIBE → neural_encoding_score (used in ROI formula)
RIGHT:  storyboard images → TRIBE → neural_encoding_score (gate before video generation)
```
TRIBE predicts brain response to actual stimuli. Scoring a text description of a visual is not what the model was trained to do.

### 2. The ROI formula
```python
# This is invented science
roi_score = (
    0.30 * pain_intensity +
    0.25 * pattern_fit +
    0.25 * tribe_neural_score +  # wrong input anyway
    0.15 * novelty_score +
    0.05 * visual_feasibility
)
```
No empirical basis for these weights. Pain intensity is not provably 2× more predictive than novelty for Mamaearth's funnel. This formula creates false confidence in a number that has no ground truth validation yet.

### 3. Video generation scope
Wan 2.1 generates ~5-second clips with limited narrative control. The spec describes coherent 4-scene 15-second UGC ads from text prompts alone. This doesn't exist in current open-source models. The fix: use ArtCraft for reference image generation → image-to-video (not text-to-video).

### 4. Model stack overengineering
BERTopic + SBERT + GoEmotions + Llama-3-8B + TRIBE + FAISS + Wan 2.1 + AnimateDiff + FFmpeg running in sequence is 8+ failure points. GoEmotions is redundant — SBERT clustering captures semantic emotion well enough for the clustering task.

### 5. TRIBE model provenance (open question)
The install script uses `pip install -e .` on a local `tribev2` package. Meta's TRIBE v2 is a research model — it's unclear whether this is the actual Meta weights or a third-party reimplementation. This matters significantly. If it's a reimplementation, its fMRI-grounding claim needs separate validation before weighting it at 25% of any scoring formula.

---

## Corrected Architecture

```
┌──────────────────────────────────────────────────────┐
│  LAYER 1: HIERARCHICAL INSIGHT MINING                │
│  Input: 25K Reddit posts/comments from FAQ pipeline  │
│         SQLite (reddit_posts table)                  │
│                                                      │
│  Stage 1 — PRE-FILTER (regex, deterministic):       │
│  • Drop length > 1500 chars                          │
│  • Drop reference markers: [N] citations, et al.,    │
│    pubmed, doi:, "Source:", blockquotes (>)          │
│                                                      │
│  Stage 2 — EXTRACT (Gemini 3.1 Pro):                │
│  • Per text → one short concern string or null       │
│  • Reject textbook/expert content explicitly         │
│  • Batched 50/call, JSON response                    │
│                                                      │
│  Stage 3a — TIGHT CLUSTERING (cosine 0.35):         │
│  • all-MiniLM-L6-v2 embeddings on concerns           │
│  • Agglomerative clustering → fine sub-pains         │
│                                                      │
│  Stage 3b — LOOSE CLUSTERING (cosine 0.55):         │
│  • Second pass on sub-cluster centroids              │
│  • Merges sub-pains into umbrella themes             │
│                                                      │
│  Stage 4 — BRAND FIT (cosine, no LLM):              │
│  • Embed all 1,510 products once (cached .npz)      │
│  • Score theme centroid vs product embeddings       │
│  • Drop themes with no fit > 0.40                    │
│                                                      │
│  Stage 5 — LABEL (Gemini 3.1 Pro, voice-anchored):  │
│  • sub_pain.user_voice: 15-22 words, Indian layman   │
│    register, anchored to real Reddit quotes         │
│  • theme.core_theme: 2-4 plain words                 │
│                                                      │
│  Output: data/insights.json                          │
│  [{                                                  │
│    "theme_id": "th-001",                             │
│    "core_theme": "dry dehydrated skin",              │
│    "frequency_score": 0.18,                          │
│    "total_units": 23,                                │
│    "matched_products": [                             │
│      {"brand": "...", "name": "...", "score": 0.71}, │
│      ...                                             │
│    ],                                                │
│    "sub_pains": [                                    │
│      {                                               │
│        "sub_pain_id": "sp-001",                      │
│        "user_voice": "...",                          │
│        "raw_themes": [...],                          │
│        "cluster_size": 8,                            │
│        "sample_quotes": [verbatim Reddit, top by ↑] │
│      },                                              │
│      ...                                             │
│    ],                                                │
│    "subreddits": [...]                               │
│  }]                                                  │
└───────────────────┬──────────────────────────────────┘
                    │
                    ▼
┌──────────────────────────────────────────────────────┐
│  LAYER 2: COMPETITOR SIGNALS  (Playwright auto-scrape)│
│  Input: 30 Indian D2C competitor brands              │
│  (Plum, mCaffeine, Minimalist, Foxtale, SUGAR,       │
│   MyGlamm, Beardo, The Man Company, Dot&Key, ...)    │
│                                                      │
│  layer2/scraper.py:                                  │
│  • Headless Chromium → facebook.com/ads/library      │
│  • country=IN, English locale forced via headers     │
│  • Anchor: span:has-text("Library ID") +             │
│    JS ancestor walk to card-shaped element           │
│  • Extract: hook (≤80 chars), ad_text, format        │
│    (image/video/carousel), active state, library_id  │
│  • Incremental save per brand                        │
│  • Rate-limited (random scroll + inter-brand pauses) │
│                                                      │
│  layer2/build_faiss_index.py:                        │
│  • Dedupe by (brand, hook)                           │
│  • all-MiniLM-L6-v2 embed → FAISS IndexFlatIP        │
│  • novelty_score = 1 - max_cosine_similarity         │
│                                                      │
│  Output: data/competitor_ads.json,                   │
│          data/competitor_hooks.faiss,                │
│          data/competitor_hooks_meta.json             │
└───────────────────┬──────────────────────────────────┘
                    │
                    ▼
┌──────────────────────────────────────────────────────┐
│  LAYER 3: ANGLE GENERATION (Gemini 3.1 Pro)          │
│  Input: data/insights.json (themed) +                │
│         data/competitor_hooks.faiss (novelty)        │
│                                                      │
│  layer3/angle_generation.py:                         │
│  Per theme → 4 distinct angles, each anchored in     │
│  ONE specific sub-pain. Gemini 3.1 Pro under a       │
│  system prompt that bakes in the DEFAULT VISUAL      │
│  AESTHETIC (Indian UGC realism):                     │
│                                                      │
│    • Talent: real Indian woman (20-35), natural      │
│      everyday look, minimal makeup, soft glow,       │
│      slightly imperfect skin texture. NOT a model.   │
│    • Camera: UGC selfie / influencer iPhone style.   │
│    • Lighting: warm indoor, soft shadows, NOT        │
│      studio key-lit.                                 │
│    • Background: cozy intimate, lamp soft-blurred.   │
│    • Mood: relatable, like a friend on the other     │
│      side of the camera.                             │
│  This default applies unless an angle's mechanic     │
│  explicitly overrides (e.g. dermatologist format).   │
│                                                      │
│  Each angle:                                         │
│  • angle_id, hook (≤12 words, Indian-layman voice)   │
│  • visual_brief (one sentence, concrete)             │
│  • emotion_arc (e.g. "frustrated → relieved")        │
│  • format (UGC_demo, before_after, talking_head,     │
│    transformation_diary, side_by_side_test, etc.)    │
│  • anchored_sub_pain (verbatim from Layer 1)         │
│  • matched_product (from theme.matched_products)     │
│  • rationale                                         │
│                                                      │
│  Output: data/angles.json                            │
└───────────────────┬──────────────────────────────────┘
                    │
                    ▼
┌──────────────────────────────────────────────────────┐
│  LAYER 3.5: TRIBE NEUROMARKETING PROFILE             │
│  (NOT a single score — 7-dimensional diagnostic)     │
│                                                      │
│  layer3_5/tribe_scorer.py:                           │
│  Loads facebook/tribev2 (~1GB checkpoint) and runs   │
│  predict() on a 15s mp4 → (T=15, V=20484) z-scored   │
│  BOLD activity on fsaverage5 cortical mesh, TR=1.0s. │
│                                                      │
│  layer3_5/roi_masks.py:                              │
│  Builds vertex-index masks once (cached as           │
│  data/roi_mask_fsaverage5.npz) from Schaefer-400     │
│  network labels + MNI coord proxies (fusiform,       │
│  amygdala, hippocampus, striatum).                   │
│                                                      │
│  layer3_5/neuromarketing_profile.py:                 │
│  Collapses (T, 20484) into 7 diagnostic dimensions   │
│  capturing the predicted user journey:               │
│                                                      │
│    1. ATTENTION CAPTURE       (0-2s, V1+salience+aud)│
│       Did they orient? Did the scroll break?         │
│    2. EMOTIONAL RESPONSE                             │
│       arousal (limbic std), valence (striatum-amyg), │
│       visceral (insula std)                          │
│    3. MEMORY ENCODING         (4-10s)                │
│       hippocampal mean × MTL-FPN coupling ×          │
│       temporal-network stability                     │
│    4. COGNITIVE FLUENCY                              │
│       DMN suppression − FPN load + language network  │
│    5. BEHAVIORAL INTENT       (10-15s)               │
│       late striatum × premotor × mPFC-striatum coh.  │
│    6. CONTEXTUAL FIT (India-aware)                   │
│       music–emotion coupling, voiceover clarity,     │
│       face-reward (high for India), platform-aligned │
│       orienting (Reels expects hook in first 1.5s)   │
│    7. PRE-REFLEXIVE IMPULSE   (first TR)             │
│       instant capture, gut valence, surprise/        │
│       prediction-error                               │
│                                                      │
│  Diagnostic flags: low score on any dimension →      │
│  specific creative-fix from DIAGNOSTIC_PLAYBOOK      │
│  (e.g. "low fluency → simplify copy, fewer scenes"). │
│                                                      │
│  Calibration status flag: "uncalibrated_directional  │
│  _only" until a labeled reference corpus exists.     │
│                                                      │
│  layer3_5/storyboard_to_video.py:                    │
│  Converts 4 storyboard images → 15s mp4 (Ken Burns   │
│  zoom-pan + crossfades) so TRIBE has temporal input. │
│  Pure ffmpeg.                                        │
│                                                      │
│  Output per video: data/tribe_predictions/<id>.npy   │
│                    + JSON profile with 7 dimensions  │
│                    + diagnostic_flags                │
└───────────────────┬──────────────────────────────────┘
                    │
                    ▼
┌──────────────────────────────────────────────────────┐
│  LAYER 4: REFERENCE-GUIDED VIDEO GENERATION          │
│  (Documented; not autonomously runnable on Mac)      │
│                                                      │
│  Step 1 — ArtCraft (human, GUI):                     │
│  • Scene blocking, mannequin posing, lighting        │
│  • Export: 4 reference images per ad                 │
│                                                      │
│  Step 2 — Wan 2.1 Turbo (image-to-video):            │
│  • Reference image + motion prompt → ~5s clip        │
│  • Slow on Mac MPS (~10-20 min/scene); cloud GPU rec │
│                                                      │
│  Step 3 — FFmpeg assembly:                           │
│  • Stitch 4 clips → 15s; voice (gTTS) + text overlay │
│                                                      │
│  Step 4 — UGC post-processing:                       │
│  • Subtle grain, handheld stabilize, natural grade   │
│                                                      │
│  Step 5 — TRIBE final profile (diagnostic, not gate):│
│  • Re-score finished video, compute score_delta vs   │
│    storyboard profile per dimension                  │
│  • Flag for human review if any dim drops > 0.15     │
│  • Never auto-reject — compute is already spent      │
│                                                      │
│  Output: draft_<angle_id>.mp4 +                      │
│          generation_metadata.json                    │
└──────────────────────────────────────────────────────┘
```

---

## On the ROI Formula

The original weights have no empirical basis:

```python
# Don't use this until you have campaign data
roi_score = 0.30 * pain + 0.25 * pattern + 0.25 * tribe + 0.15 * novelty + 0.05 * feasibility
```

**What to do instead:**

Phase 1 (now — no live data): Use qualitative tiers. Ship Tier A ads first.

Phase 2 (after first 10+ ads have run): Fit weights from actual performance.
```python
# Once you have: ctr[], hook_retention_3s[], roi_scores_per_component[]
from sklearn.linear_model import Ridge
model = Ridge().fit(component_matrix, actual_ctr)
# Now your weights mean something
```

Phase 3: Incorporate TRIBE scores into the formula only after validating
that TRIBE scores correlate with your actual ad performance data.

---

## Realised Model Stack

| Component | Model / Tool | Where it runs |
|-----------|------|----------|
| Per-text concern extraction | Gemini Flash | layer1, project venv (Python 3.14) |
| Concern clustering + product fit | sentence-transformers `all-MiniLM-L6-v2` + sklearn AgglomerativeClustering | layer1 |
| Sub-pain + theme labeling | Gemini 3.1 Pro | layer1 |
| Competitor scraping | Playwright (Chromium) | layer2-venv (Python 3.12) |
| Hook novelty index | sentence-transformers + FAISS | layer2 |
| Angle generation | Gemini 3.1 Pro (with Indian UGC aesthetic baked into system prompt) | layer3 |
| Neural scoring | TRIBE v2 + Schaefer-400 ROI masks via nilearn | tribe-venv at `/Users/diyasaraf/tribev2/venv/` |
| Storyboard → 15s video | FFmpeg Ken Burns + crossfades | shell |
| Scene blocking (manual) | ArtCraft (Rust GUI) | desktop |
| Image-to-video | Wan 2.1 Turbo | not installed (cloud GPU recommended) |
| Final assembly | FFmpeg | shell |

**Dropped from original spec:** GoEmotions (SBERT subsumes it); AnimateDiff (Wan 2.1 image-to-video handles motion); Llama-3-8B for angles (Gemini Pro is cheaper, simpler, and we already have the auth wired up); BERTopic (replaced with sentence-transformers + Agglomerative — same outcome, less brittle).

**Indian-context defaults baked in (don't re-litigate):**
- Layer 1 voice prompt: Indian layman, casual, no forced Hindi, no clinical jargon
- Layer 1 quote anchoring: real Reddit quotes passed into the prompt as voice reference
- Layer 3 visual aesthetic: Indian UGC realism (iPhone selfie register, warm indoor lighting, natural everyday talent)
- Layer 3.5 contextual fit: weighs music–emotion coupling, voiceover clarity, face reward (high for India), Reels-aligned orienting (hook in first 1.5s)

---

## What's Built vs Pending

### ✅ Built (and either running or smoke-tested)
- `layer1/insight_mining.py` — full hierarchical pipeline with checkpointing + retry+backoff on Gemini Pro 504s + incremental save of themes
- `layer1/smoke_test.py` — random-N sample variant; passed clean on 500-unit run
- `layer2/scraper.py` — Playwright Ads Library scraper, English-locale-forced, ancestor-walk parsing
- `layer2/build_faiss_index.py` — dedupe + embed + FAISS hook index
- `layer2/competitor_brands.py` — 30 Indian D2C competitors curated
- `layer3/angle_generation.py` — Gemini Pro angle generator with Indian UGC aesthetic baked in
- `layer3_5/tribe_scorer.py` — TribeModel.predict wrapper with device auto-detect
- `layer3_5/neuromarketing_profile.py` — 7-dim profile (India-aware) with diagnostic playbook
- `layer3_5/roi_masks.py` — vertex-index mask builder; ✅ run, all 16 ROIs populated
- `layer3_5/storyboard_to_video.py` — FFmpeg Ken Burns + crossfade utility

### 🟡 In flight (background)
- Layer 1 full run (24,825 units) — extracting at ~70-80% as of pause; saves to `data/insights.json`
- Layer 2 full scrape (30 brands × 30 ads ≈ 900) — saves to `data/competitor_ads.json`

### ❌ Pending (need human or external resource)
- **Reference corpus** for TRIBE calibration — 30-50 labelled ads (high/medium/low historical CTR) to fit isotonic regression converting raw z-scored profile dimensions → business-meaningful percentiles. Until this exists, all profiles are flagged `uncalibrated_directional_only`.
- **Wan 2.1 Turbo install** — ~10GB model, slow inference on Mac MPS (~10-20 min/scene). Recommend cloud GPU. Not autonomously installable overnight.
- **End-to-end test on a real ad video** — needs a sample 15s mp4 to run through the full TRIBE → 7-dim profile pipeline and validate dimension behaviour against intuition.

---

## On the ROI Formula (still applies)

The original spec's weighted ROI formula is uncalibrated. Use qualitative tiers (Tier A high pain + high novelty, Tier B high pain + low novelty, Tier C reject) until 10+ generated ads have run live and weights can be fit from real CTR data. TRIBE profile dimensions go into that fit later, not as a priori weights.

---

## Open Questions

1. **TRIBE on Mac MPS** — Untested at runtime as of session pause. The model loads fine; predict() may be too slow for iteration. May need cloud GPU (RunPod / Colab A100) for production scoring.
2. **ROI mask quality** — Schaefer-400 + MNI coord proxies are usable defaults. Research-grade work (Glasser MMP1.0, fine-grained anatomical labels) would improve fusiform/striatum precision.
3. **Reference corpus sourcing** — Do we have historical Mamaearth Meta ads with CTR / hook-retention metrics that can serve as the labelled corpus? That's the unblock for calibration.
4. **Layer 4 hardware path** — Is Wan 2.1 inference on cloud GPU acceptable, or do we need to keep generation local for IP / cost reasons?

---

## What This Engine Actually Is

Not a fully autonomous ad generation system. At current capability:

```
Automated:  Reddit → insights → angles → storyboard → 15s video → TRIBE 7-dim profile
Human:      angle selection · ArtCraft scene blocking · final approval
Automated:  video generation · assembly · UGC filters · TRIBE re-score · diagnostic flags
```

The human steps aren't weakness — they're where creative judgement lives. The engine's value is two-fold: (1) compressing the research-to-brief cycle from days to minutes by surfacing real Indian user pain in their own language, grounded in actual product portfolio fit; (2) catching weak concepts early — before storyboards become videos, and before videos get spend.
