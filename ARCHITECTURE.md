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
│  LAYER 2: COMPETITOR SIGNALS                         │
│  Input: manually seeded Meta ads + metadata          │
│                                                      │
│  Note: Meta Ads Library API exposes limited          │
│  creative data. Manual curation of ~50 ads           │
│  is faster and more reliable than API scraping.      │
│                                                      │
│  FAISS index on hook embeddings for novelty          │
│  → novelty_score = 1 - max_cosine_similarity         │
│                                                      │
│  Output: competitor_signals.json + FAISS index       │
└───────────────────┬──────────────────────────────────┘
                    │
                    ▼
┌──────────────────────────────────────────────────────┐
│  LAYER 3: ANGLE GENERATION + QUALITATIVE SCORING     │
│  Input: top insights + competitor signals            │
│                                                      │
│  Llama-3-8B-Instruct (4-bit) generates 5-10 angles  │
│  per insight                                         │
│                                                      │
│  Scoring (honest version):                           │
│  • pain_intensity: from BERTopic cluster metrics     │
│  • novelty_score: FAISS cosine distance              │
│  • pattern_fit: LLM self-assessed, 0-1               │
│  • No TRIBE here — TRIBE needs visuals, not text     │
│                                                      │
│  ROI formula: DO NOT use until you have real         │
│  performance data to calibrate weights.              │
│  Instead use tiered ranking:                         │
│    Tier A: high pain + high novelty                  │
│    Tier B: high pain + low novelty (proven but tired)│
│    Tier C: low pain (reject)                         │
│                                                      │
│  Human selects top 3-5 angles for generation         │
│                                                      │
│  Output: ranked_angles.json + scene_graphs.json      │
└───────────────────┬──────────────────────────────────┘
                    │
                    ▼
┌──────────────────────────────────────────────────────┐
│  LAYER 3.5: TRIBE PRE-FILTER  ← corrected position  │
│  Input: storyboard images (SDXL, 4 frames per angle) │
│                                                      │
│  Generate cheap storyboard images first:             │
│  scene_1.png, scene_2.png, scene_3.png, scene_4.png  │
│                                                      │
│  TRIBE v2 scores each set of storyboard frames:      │
│  → neural_encoding_score (predicted memorability)    │
│  → memory_retention_estimate                         │
│  → emotional_arousal_profile                         │
│  → attention_peak_timing                             │
│                                                      │
│  Gate: only angles scoring > 0.70 proceed to         │
│  full video generation. This preserves TRIBE's       │
│  actual value — filtering wasted GPU compute —       │
│  without asking it to score text it wasn't           │
│  trained on.                                         │
│                                                      │
│  Output: filtered_angles.json + tribe_scores.json    │
└───────────────────┬──────────────────────────────────┘
                    │
                    ▼
┌──────────────────────────────────────────────────────┐
│  LAYER 4: REFERENCE-GUIDED VIDEO GENERATION          │
│  Input: approved angle + scene graph                 │
│                                                      │
│  Step 1 — ArtCraft (human-in-loop, GUI tool):        │
│  • Block each scene using 3D compositing             │
│  • Mannequin posing for character consistency        │
│  • Set lighting, depth, framing per scene            │
│  • Export: 4 reference images (one per scene)        │
│                                                      │
│  Step 2 — Wan 2.1 Turbo (image-to-video):           │
│  • Input: reference image + motion prompt            │
│  • Generate ~5s clip per scene                       │
│  • Image-to-video gives far better consistency       │
│    than text-to-video for character/environment      │
│                                                      │
│  Step 3 — FFmpeg assembly:                           │
│  • Stitch 4 clips → 15-18s draft                    │
│  • Add voice (gTTS or ElevenLabs)                   │
│  • Add text overlays                                 │
│                                                      │
│  Step 4 — UGC post-processing:                      │
│  • subtle_grain(0.15)                               │
│  • handheld_stabilize(minimal)                       │
│  • natural_color_grade                               │
│                                                      │
│  Step 5 — TRIBE final score (diagnostic, not gate):  │
│  • Score final video frames + audio together         │
│  • Compute score_delta:                              │
│    storyboard_tribe_score - final_video_tribe_score  │
│  • Never auto-reject — compute is already spent      │
│  • Flag for human review if delta > 0.15             │
│    (signals generation failed to execute concept)    │
│  • Log delta across videos to calibrate:             │
│    high delta consistently → fix generation params   │
│    low delta consistently → storyboard gate reliable │
│                                                      │
│  Output: draft_ang001.mp4 + generation_metadata.json │
│  {                                                   │
│    "storyboard_tribe_score": 0.84,                   │
│    "final_tribe_score": 0.81,                        │
│    "score_delta": 0.03,   // good — concept held     │
│    "flag_for_review": false                          │
│  }                                                   │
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

## Lean Model Stack

| Component | Model | Why keep |
|-----------|-------|----------|
| Insight clustering | BERTopic + all-MiniLM-L6-v2 | Lightweight, proven on short consumer text |
| Novelty filtering | FAISS + Sentence-Transformers | Fast, no GPU needed |
| Angle generation | Llama-3-8B-Instruct (4-bit) | Strong reasoning, 8GB VRAM |
| Storyboard generation | SDXL Turbo | Fast, cheap, good enough for TRIBE input |
| Neural scoring | TRIBE v2 (local) | Legitimate fMRI-grounded scoring on visuals |
| Scene blocking | ArtCraft (GUI) | Character consistency across scenes |
| Video generation | Wan 2.1 Turbo (image-to-video) | Better control than text-to-video |
| Assembly | FFmpeg | No alternative needed |

**Removed from original spec:** GoEmotions (redundant with SBERT), AnimateDiff (Wan 2.1 image-to-video handles motion better with references).

---

## Build Order (2 Weeks)

### Week 1: Insight → Angle → Scene Graph
```
Day 1-2: BERTopic pipeline on existing Reddit data
         → insights.json with pain_point, intensity, quotes

Day 3-4: Competitor hook library
         → manual seed 50 ads → FAISS index → novelty scoring

Day 5-6: Llama-3-8B angle generator + qualitative tier ranking
         → Streamlit review UI (human selects top angles)

Day 7:   Scene graph builder
         → structured 4-scene brief per approved angle
```

### Week 2: Storyboard → TRIBE Gate → Video
```
Day 8-9: SDXL storyboard generation (4 frames per angle)
         → TRIBE v2 scoring pipeline
         → threshold filter (>0.70 proceeds)

Day 10-11: ArtCraft reference blocking workflow
           → document the human steps clearly
           → Wan 2.1 image-to-video per scene

Day 12-13: FFmpeg assembly + UGC post-processing
           → voice layer (gTTS for now)
           → text overlay renderer

Day 14:   End-to-end test on 3 insights
          → validate TRIBE storyboard scores vs final video quality
          → document what breaks
```

---

## Open Questions Before Building

1. **TRIBE model provenance** — Is the local `tribev2` package the actual Meta weights or a reimplementation? Run it on a known high/low quality ad pair and check if scores align with intuition before trusting it in the pipeline.

2. **TRIBE inference latency** — If scoring 4 storyboard images takes >30s, reconsider whether it's worth the pre-filter step or if it's better used only as a final validator.

3. **ArtCraft API layer** — The repo has API endpoints. Worth checking if scene blocking can be partially scripted, or whether it remains fully manual.

4. **Reddit data quality** — What category/product scope is the existing scraped data? Determines whether BERTopic will produce clean clusters or noisy ones.

---

## What This Engine Actually Is

Not a fully automated ad generation system. At current model capability:

```
Automated:   Reddit clustering → angle scoring → storyboard gen → TRIBE gate
Human:       Angle selection → ArtCraft scene blocking → final approval
Automated:   Video generation → assembly → UGC filters → output
```

The human steps are not a weakness. They're where creative judgment should live. The engine's value is compressing the research-to-brief cycle from days to minutes, and filtering bad concepts before they consume GPU time.
