# Overnight Pickup — Read This First

**Session paused:** 2026-04-28, ~3am IST. User went to sleep, expected to resume in the morning.

**Read order on resume:**
1. This file
2. `MEMORY.md` index (auto-loaded by Claude Code)
3. `ARCHITECTURE.md` for the corrected design
4. Check the task outputs listed below

---

## Background tasks that were still running when session paused

These were started via Claude Code bash background tasks. They keep running on the user's machine independently of any Claude session. Their output files live at `/private/tmp/claude-502/.../tasks/<task-id>.output`.

| Task ID | What | Where output lands | Expected duration |
|---------|------|--------------------|-------------------|
| `bm2gnkda7` | **Full Layer 1 run** on 24,825 user-voice units | `data/insights.json` + stdout to task log | 40-50 min |
| `b76b176fc` | setuptools retry for tribe-venv | tribe-venv/ | 1-5 min if PyPI cooperates |
| `bf2a4ijld` | setuptools install for wan-venv | wan-venv/ | 1-5 min if PyPI cooperates |

**First thing to do on resume:** check completion status:
```bash
ls -la /private/tmp/claude-502/-Users-diyasaraf-Documents-Claude-Projects-Meta-ad-generation/*/tasks/bm2gnkda7.output
ls -la "/Users/diyasaraf/Documents/Claude/Projects/Meta ad generation/data/insights.json"
```

---

## Current implemented state

### Layer 1: Hierarchical Insight Mining — `1_insights/`
- `insight_mining.py` — full pipeline (filter → extract → cluster → theme group → brand fit → label)
- `smoke_test.py` — random 500-unit smoke test
- `gemini_client.py` — copied from FAQ pipeline, uses local service account auth
- **Smoke test passed cleanly.** Output at `data/insights_smoke.json`. Top 5 themes:
  - acne breakouts/bumps (n=35) → Dr. Sheth's Cleanse & Prevent Acne Combo (0.74)
  - oily scalp/dandruff/hairfall (n=22) → BBlunt Intense Moisture Hair Kit (0.67)
  - uneven skin texture (n=19) → Derma Co Go-To Regimen (0.68)
  - pigmentation/dark spots (n=11) → Mamaearth Bye Bye Dark Circles (0.63)
  - dry sensitive skin (n=9) → Dr. Sheth's Skin Brightening (0.58)

### Layer 3: Concept, Execution, and Visual-Angle Flow — `3_creative/`
- `concept_generation.py` — reads `data/insights.json`, generates 1-2 big-idea concepts per theme
- `build_execution_variant_library.py` — distills competitor analysis into reusable execution archetypes by category/intent
- `angle_generation.py` — despite the filename, reads `data/concepts.json` and generates 4 execution variants per concept using Gemini Pro, now with competitor-derived execution priors injected into the prompt
- `visual_angle_exploration.py` — creates ArtCraft/storyboard-facing visual viewpoint variants, preferably from selected execution variants rather than raw concepts
- Current outputs / contracts:
  - `data/execution_variant_library.json`
  - `data/concepts.json`
  - `data/execution_variants.json` (mirrored to legacy `data/angles.json`)
  - `data/visual_angle_variants.json`
  - `data/approved_generation_plans.jsonl`
- Additional logic now implemented:
  - execution generation checkpointing + retries
  - generation status artifact at `data/execution_variant_generation_status.json`
  - approved-plan validation by beat coverage
  - production can build from `--plan-id` instead of bypassing the plan

### ArtCraft handoff — `tools/artcraft_handoff.py`
- The ArtCraft integration is now a **real filesystem handoff**, not just a conceptual note.
- Export path:
  - `data/artcraft_exports/<plan_id>/`
- Return path:
  - `data/artcraft_returns/<plan_id>/`
- A plan can export:
  - `manifest.json`
  - beat-level JSON files
  - `return.template.json`
- Production can import returned storyboard frames / camera notes through the approved plan.

### Graph / benchmark layer — `tools/`
- `graph_models.py` — builds graph-ready TRIBE timelines normalized to `0–100` with `50` baseline
- `benchmark_sets.py` — groups graph-backed ads into category benchmark readiness sets
- `variation_sets.py` — groups related generated ads into experiment families
- `category_intelligence.py` — builds category-level competitor summaries
- `review_app.py` — current local Streamlit workbench for insights, competitors, graph analysis, ArtCraft handoff, diagnostics, and final review

### Project settings — `.claude/settings.json`
Allowlist on Bash/Edit/Write/Read/WebFetch within this project. Deny on git push, hard reset, rm -rf root/home. Created so the user could go to sleep without approving every tool call.

---

## What's blocked or pending

### TRIBE / benchmark data coverage
- Mac-local TRIBE video inference is still not the main path.
- The reliable path remains cloud scoring or manual `preds.npy` import.
- At least one competitor sunscreen TRIBE output has already been ingested manually into:
  - `data/tribe_predictions/3844531592455035/`
- The biggest remaining blocker is **coverage**, not code:
  - more competitor base creatives need `preds.npy` + `profile.json`
  - benchmark sets stay weak until that data lands
- Current rule:
  - score **base competitor creatives only**
  - do not count ablation variants (`_full`, `_blurred`, `_no_audio`, `_no_video`, `_no_voice`) as separate competitors
  - collapse obvious duplicate creative families before benchmark aggregation

### UI / product structure
- The Streamlit workbench is functional and locally runnable.
- It now contains the right capabilities, but it is still an internal workbench, not the final simplified product IA.
- The intended final IA is:
  - `Discover`
  - `Analyze`
  - `Create`
  - `Approve`

### Higher-fidelity generation
- Production is now plan-aware and ArtCraft-aware, but output quality is still constrained by current generation quality.
- Scene-json-driven generation is not deeply implemented.
- Build metadata is richer now, including beat-to-anchor traceability, but this is still not a polished creative-production stack.

---

## Critical user preferences (DO NOT re-litigate)

1. **Indian layman voice** — plain, casual, NOT clinical, NOT forced Hindi, NOT Western beauty blog tone
2. **Voice anchoring from real quotes** — pass actual cluster quotes to label prompt, mirror their register
3. **Hierarchical output** — theme (umbrella) → sub_pains (specific manifestations) → quotes
4. **Brand fit via cosine similarity** on actual product embeddings, NOT LLM judgment of brand portfolios
5. **Raw verbatim quotes** are the gold — never truncate or paraphrase them in output
6. **`gemini-3.1-pro-preview`** is the Pro model ID. Flash for extraction, Pro for labels and themes.
7. **No hardcoded subreddit lists or pain word lists** — let Gemini's null returns filter naturally
8. **Push back, don't agree-and-build.** User explicitly asked me to critique my own approaches before implementing.

## What user pushed back on (DO NOT REPEAT)

- Initial flat clusters → wanted hierarchy
- Hardcoded subreddit allowlist → wanted dynamic
- Hardcoded `PAIN_WORDS` keyword filter → drop entirely, Gemini handles semantic
- "Forced Hindi phrases" in label prompt → match register of actual quotes
- "Reflexive hide-it pattern" (logged in mistakes skill) — when something doesn't work, fix it, don't hide it
- Claiming TRIBE was "neuroscience theater" without checking it (logged in mistakes skill) — verify before dismissing
- Piping `| tail` to backgrounded pip and reporting "silent install" (logged in mistakes skill)

---

## Brand portfolio (verified from `products` table in FAQ pipeline DB)

| Brand | Count | Coverage |
|-------|-------|----------|
| Mamaearth | 529 | Broad: skincare, haircare, makeup, baby, body |
| Aqualogica | 358 | Hydration-focused skincare |
| The Derma Co | 256 | Actives: vit C, retinol, AHA/BHA, kojic |
| BBlunt | 243 | Haircare: shampoo, conditioner, colour, styling |
| Dr. Sheth's | 124 | Indian-skin focused: pigmentation, sensitive |

**Total: 1,510 products embedded once and cached at `data/product_embeddings.npz`.**

---

## DB paths

- Reddit data: `/Users/diyasaraf/Documents/Claude/Projects/FAQ content pipeline/data/bpc_pipeline.db` → `reddit_posts` table (8,894 posts)
- Same DB → `products` table (1,510 products)
- TRIBE source: `vendor/tribev2/`

---

## To push to GitHub when you wake up

Local commit is already done. To push:

```bash
cd "/Users/diyasaraf/Documents/Claude/Projects/Meta ad generation"
gh auth login   # interactive — choose GitHub.com, HTTPS, browser auth
gh repo create meta-ad-engine --private --source=. --push
```

That's it — one command after auth. If you prefer pushing to an existing remote:

```bash
git remote add origin <your-remote-url>
git push -u origin main
```

---

## Current quick-start

To inspect the current UI locally:

```bash
cd "/Users/diyasaraf/Documents/Claude/Projects/Meta ad generation"
venv/bin/streamlit run tools/review_app.py
```

To strengthen sunscreen benchmarks next:

1. score more **base** sunscreen competitor creatives via cloud/Colab
2. place each under `data/tribe_predictions/<library_id>/`
3. build `profile.json` with `4_tribe/build_profile_from_preds.py`
4. reopen the workbench to see stronger benchmark coverage
