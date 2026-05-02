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

## Competitor Ad Identity Rules

Before any benchmark or category summary is trusted, competitor media has to be
interpreted using three distinct identity levels:

### 1. Canonical competitor ad

This is the **base creative** that should count as one benchmark member.

Examples:
- `3844531592455035`
- `1171488621550805`
- `1446714096566823`

Canonical competitor ads are the units that should:
- count toward category benchmark coverage
- receive TRIBE scoring for standard competitor comparison
- appear in competitor averages and "best competitor" logic

### 2. Duplicate creative family

Meta Ads Library can expose the same or near-identical creative through
multiple `library_id`s. These should not be treated as independent evidence.

Common symptoms:
- same brand
- same hook or near-identical hook
- same duration
- same creative-analysis fingerprint
- same or near-identical downloaded video

Example in the sunscreen vertical:
- `1184238083547018`
- `2621442298240945`
- `747555491544673`

These likely represent one Earth Rhythm creative family, not three unique
creative learnings. For category benchmarking, pick one canonical member or
collapse them into a family object before aggregation.

### 3. Ablation / diagnostic variants

Files like:
- `1171488621550805_full.mp4`
- `1171488621550805_blurred.mp4`
- `1171488621550805_no_audio.mp4`
- `1171488621550805_no_video.mp4`
- `1171488621550805_no_voice.mp4`

are **not separate competitor ads**. They are derived experimental inputs used
for modality-level analysis only.

These should:
- never increase competitor benchmark counts
- never appear as separate cards in competitor summary grids
- never be treated as distinct market learnings

They may be used later for:
- modality attribution
- directional causal probing
- research-only ablation studies

### Practical benchmark rule

For the current product version:
- benchmark on **base competitor creatives only**
- ignore ablation variants for default UI and benchmark summaries
- collapse obvious duplicate creative families before category aggregation

This keeps competitor counts honest and avoids overweighting one successful ad
simply because it exists in multiple library records or analysis variants.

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
│  2_competitors/scraper.py:                                  │
│  • Headless Chromium → facebook.com/ads/library      │
│  • country=IN, English locale forced via headers     │
│  • Anchor: span:has-text("Library ID") +             │
│    JS ancestor walk to card-shaped element           │
│  • Extract: hook (≤80 chars), ad_text, format        │
│    (image/video/carousel), active state, library_id  │
│  • Incremental save per brand                        │
│  • Rate-limited (random scroll + inter-brand pauses) │
│                                                      │
│  2_competitors/build_faiss_index.py:                        │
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
│  LAYER 3: CONCEPT + EXECUTION GENERATION             │
│  Input: data/insights.json (themed) +                │
│         data/competitor_hooks.faiss (novelty)        │
│                                                      │
│  3_creative/build_execution_variant_library.py:      │
│  Distills competitor creative analysis into          │
│  reusable execution archetypes by category × intent. │
│  Example: influencer-handheld + face-closeup +       │
│  problem-solution + early hook landing.              │
│                                                      │
│  3_creative/concept_generation.py:                   │
│  Per theme → 1-2 big-idea concepts (narrative        │
│  spine + protagonist + world + story device),        │
│  conditioned on both winning-pattern summaries and   │
│  execution-prior archetypes from competitor ads.     │
│                                                      │
│  3_creative/angle_generation.py:                     │
│  Despite the historical filename, this currently     │
│  generates 4 distinct EXECUTION VARIANTS per         │
│  concept, each anchored in ONE specific sub-pain.    │
│  Gemini 3.1 Pro under a                              │
│  system prompt that bakes in the DEFAULT VISUAL      │
│  AESTHETIC (Indian UGC realism) plus competitor-     │
│  derived execution priors:                           │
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
│  This default applies unless an execution's mechanic  │
│  explicitly overrides (e.g. dermatologist format).   │
│                                                      │
│  Each execution variant:                             │
│  • angle_id, hook (≤12 words, Indian-layman voice)   │
│  • story_device                                      │
│  • emotion_arc (e.g. "frustrated → relieved")        │
│  • shot_prompts (timed beat-level visual plan)       │
│  • voiceover_script + text_overlays                  │
│  • anchored_sub_pain (verbatim from Layer 1)         │
│  • matched_product (from theme.matched_products)     │
│  • rationale                                         │
│                                                      │
│  Output: data/execution_variants.json                │
└───────────────────┬──────────────────────────────────┘
                    │
                    ▼
┌──────────────────────────────────────────────────────┐
│  LAYER 3c: VISUAL ANGLE EXPLORATION                 │
│                                                      │
│  3_creative/visual_angle_exploration.py:            │
│  Takes approved execution variants (preferred) or    │
│  concepts (fallback) and emits ArtCraft/storyboard   │
│  viewpoint candidates for each beat: front close-up, │
│  three-quarter demo, side-profile texture, top-down  │
│  product handling, over-shoulder mirror, etc.        │
│                                                      │
│  Output: data/visual_angle_variants.json             │
└───────────────────┬──────────────────────────────────┘
                    │
                    ▼
┌──────────────────────────────────────────────────────┐
│  HUMAN-IN-THE-LOOP: APPROVED GENERATION PLAN         │
│                                                      │
│  tools/review_app.py:                                │
│  User selects:                                       │
│  • one execution variant                             │
│  • one or more visual-angle variants per beat        │
│  • ArtCraft return artifact contract                 │
│                                                      │
│  Output: data/approved_generation_plans.jsonl        │
│  This is the formal handoff artifact into final      │
│  generation before Veo runs.                         │
│                                                      │
│  5_production/build_ad.py can now consume this plan  │
│  directly (`--plan-id`) and, when present, use       │
│  imported ArtCraft return frames / camera notes as   │
│  generation-time guidance.                           │
└───────────────────┬──────────────────────────────────┘
                    │
                    ▼
┌──────────────────────────────────────────────────────┐
│  LAYER 3.5: TRIBE NEUROMARKETING PROFILE             │
│  (NOT a single score — 7-dimensional diagnostic)     │
│                                                      │
│  4_tribe/tribe_scorer.py:                           │
│  Loads facebook/tribev2 (~1GB checkpoint) and runs   │
│  predict() on a 15s mp4 → (T=15, V=20484) z-scored   │
│  BOLD activity on fsaverage5 cortical mesh, TR=1.0s. │
│                                                      │
│  4_tribe/roi_masks.py:                              │
│  Builds vertex-index masks once (cached as           │
│  data/roi_mask_fsaverage5.npz) from Schaefer-400     │
│  network labels + MNI coord proxies (fusiform,       │
│  amygdala, hippocampus, striatum).                   │
│                                                      │
│  4_tribe/neuromarketing_profile.py:                 │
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
│  Input: real Veo-generated mp4 from Layer 4.         │
│  (Pre-Veo Ken-Burns storyboard utility lives in       │
│   archive/pre_veo/ — kept for reference only.)        │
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

## What's Built vs Pending  (current state)

### ✅ Built and running
- **Layer 1** (`1_insights/insight_mining.py`) — hierarchical Reddit pain mining with product-fit matching and Indian-layman voice labels. Canonical output: `data/insights.json`.
- **Layer 2 ingestion** (`2_competitors/scraper.py`, `2_competitors/download_long_runners.py`) — competitor metadata + local long-runner video corpus. Canonical outputs: `data/competitor_ads.json`, `data/competitor_videos/`.
- **Layer 2 creative analysis** (`2_competitors/analyze_creative.py`, `2_competitors/event_log_extractor.py`, `2_competitors/extract_winning_patterns.py`) — creative structure extraction, event logs, and lift-scored winning-pattern summaries by `category × intent`.
- **Execution variant library** (`3_creative/build_execution_variant_library.py`) — competitor-derived execution archetypes. Canonical output: `data/execution_variant_library.json`.
- **Layer 3a concept generation** (`3_creative/concept_generation.py`) — concepts now use both Reddit pain and competitor execution priors.
- **Layer 3b execution generation** (`3_creative/angle_generation.py`) — despite the filename, this is the execution generator. It now checkpoint-saves partial progress, retries remote generation, and writes status to `data/execution_variant_generation_status.json`. Canonical output: `data/execution_variants.json` (mirrored to legacy `data/angles.json`).
- **Layer 3c visual-angle exploration** (`3_creative/visual_angle_exploration.py`) — generates ArtCraft/storyboard-facing visual viewpoint variants from execution beats. Canonical output: `data/visual_angle_variants.json`.
- **Approved generation plan** (`tools/review_app.py` → `data/approved_generation_plans.jsonl`) — explicit handoff artifact linking one execution variant, selected visual-angle variants by beat, and expected ArtCraft return type.
- **ArtCraft filesystem handoff** (`tools/artcraft_handoff.py`) — export/import loop is implemented. Export root: `data/artcraft_exports/<plan_id>/`; return root: `data/artcraft_returns/<plan_id>/`.
- **Plan-aware production** (`5_production/build_ad.py`) — builds can now run from `--plan-id`, consume imported ArtCraft frames / notes, enrich prompts with selected visual-angle metadata, and emit richer build manifests including `shot_anchor_map`.
- **TRIBE profile pipeline** (`4_tribe/build_profile_from_preds.py`, `4_tribe/neuromarketing_profile.py`) — local profile assembly from `preds.npy` works; canonical output: `data/tribe_predictions/<id>/profile.json`.
- **Graph model layer** (`tools/graph_models.py`) — normalizes TRIBE signals into graph-ready `0–100` timelines with `50` baseline, summaries, suggested fixes, and estimated modality mix. Canonical output: `data/graph_models/<ad_id>.json`.
- **Benchmark / variation backends** (`tools/benchmark_sets.py`, `tools/variation_sets.py`, `tools/category_intelligence.py`) — benchmark readiness, variation families, and category-level competitor intelligence are materialized into JSON artifacts.
- **Streamlit workbench** (`tools/review_app.py`) — local UI now covers insights, competitor intelligence, graph analysis, creation diagnostics, ArtCraft handoff, readiness, and final review. It is still an internal Streamlit workbench, not the final 4-tab product IA.
- **Observability** — trace IDs, review logs, approved-plan logs, and build metadata are all persisted.

### 🟡 In flight
- **Competitor TRIBE coverage** — the code paths are ready, but benchmark strength is limited until more competitor base creatives are scored and added under `data/tribe_predictions/<library_id>/`.
- **UI consolidation** — the current workbench contains the right capabilities, but not yet the final simplified 4-tab product structure (`Discover / Analyze / Create / Approve`).

### ❌ Known gaps not yet addressed (despite being raised)

These have come up across the conversation and are **not** in the system yet:

1. **Own-brand ad ingestion** — the pipeline is still benchmark-heavy on competitors. There is no equivalent, fully normalized own-brand historical corpus yet.

2. **Schema DB rich product data** — explored (`/Users/diyasaraf/Documents/Claude/Projects/Schema writer/output/schemas.db` has `ex:problemGraph`, `audience`, ingredient benefits) but **not wired into the brand-fit matcher or concept prompts**. Currently we still use the FAQ pipeline's shallow `name + description[:300]`.

3. **Granular emotion classification** — TRIBE outputs valence/arousal heuristics; no Plutchik-discrete-emotion classifier. No comparison of "what the ad TRIES to evoke" (Gemini-classified) vs "what TRIBE predicts." Mismatch detection not built.

4. **Element-level attribution** — per-second event logs exist, but statistical attribution from "which exact word / cut / SFX" to modeled lift is still heuristic rather than robustly estimated.

5. **Higher-fidelity generation** — production now supports plan-aware prompting and richer anchor metadata, but multi-beat consistency, deeper scene-json usage, and truly polished output quality are still not solved.

6. **TRIBE calibration to business metrics** — no labeled CTR/retention/recall data per ad. All scores are raw z-scores. Risk-flag thresholds set to placeholder 0.0. Without external performance data, every TRIBE-derived business prediction is speculative.

7. **Confidence intervals on lift scores + small-sample caveats** — current pattern extraction reports point estimates without CIs. With n=4-22 ads per bucket, exact lift values are noisy; only direction is reliable.

8. **Final product UX** — graph-first diagnostics are built in Streamlit, but the intended simplified 4-tab product experience is not yet implemented.

9. **Deep ArtCraft integration** — current integration is a file-based handoff, not direct project/scene synchronization.

---

## Sunscreen Vertical Calibration Experiment (in-progress)

**Hypothesis:** *Can our pipeline produce sunscreen ads whose 7-dim TRIBE-derived profiles match or exceed those of long-running competitor sunscreen ads?*

**Why sunscreen:** highest-coverage benchmark (7 long-runners), strongest Reddit signal (n=445 sub-pains), Honasa portfolio depth (Aqualogica + BBlunt + Mamaearth + Derma Co all have sunscreen SKUs), culturally specific user pain (white cast, oily, dusky skin) — clean test case.

### Phases

| Phase | What | Output | Cost | Time |
|---|---|---|---|---|
| 0 — Pre-experiment groundwork | Scrape Mamaearth own ads · wire Schema DB · Veo image-to-video + Indian TTS | Internal corpus + better generation pipeline | ~$1 | 1 hr |
| 1 — Deep benchmark analysis | Score 5 competitor + N Mamaearth own sunscreen ads on TRIBE; extract per-second response curves; Gemini Vision per-second event log per ad; intended-emotion classification | Calibrated reference distribution + event-level "what's working" prior | ~$2 | 1 hr |
| 2 — Generate our 3 ads (with improvements) | Veo with reference portrait + Indian voice + 2 longer shots; 3 sunscreen angles | 3 mp4s | ~$5 | 30 min |
| 3 — Deep measurement of our ads | Same depth: TRIBE + per-second + event log + emotion intent | Our distribution | ~$0.50 | 30 min |
| 4 — Distributional + causal comparison | Median + IQR + bootstrap CI per dimension; "directionally better" vs "robustly better" called out; element-level diffs at peaks | Comparison report | $0 | 30 min |
| 5 — Attribution ablations | For our worst-dimension ad: voice-mute, video-mute, overlay-remove. Modality-level attribution. | Root-cause for any gap | ~$1 | 30 min |
| 6 — Findings + Layer 3 prompt update | Markdown report; concrete prompt patches for next iteration | `data/sunscreen_experiment_report.md` | $0 | 30 min |

**Total: ~$10, ~3 hours.**

### Success criteria

1. ≥1 of our ads matches or exceeds benchmark median on ≥3 of 7 dimensions ("directionally competitive")
2. For dimensions where we lag, ablations attribute the gap to a specific modality ("actionable improvement")
3. Our distribution variance matches benchmark variance ("creative range, not monotone")

### Honest risks

- **Production-quality gap dominates** — competitor ads = real human shoots. Ours = AI generated even after improvements. Some gap is "AI video isn't there yet" not "creative idea is weak."
- **Small samples** — n=5 benchmark + n=3 ours → wide CIs. Report ranges/IQRs not just medians.
- **TRIBE itself uncalibrated** — even comparative scores are "neural plausibility," not guaranteed market predictors.
- **Selection bias** — picked the 5 longest-running benchmarks. Median-runners might have different patterns.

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
