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

## What was built and works

### Layer 1: Hierarchical Insight Mining — `layer1/`
- `insight_mining.py` — full pipeline (filter → extract → cluster → theme group → brand fit → label)
- `smoke_test.py` — random 500-unit smoke test
- `gemini_client.py` — copied from FAQ pipeline, uses local service account auth
- **Smoke test passed cleanly.** Output at `data/insights_smoke.json`. Top 5 themes:
  - acne breakouts/bumps (n=35) → Dr. Sheth's Cleanse & Prevent Acne Combo (0.74)
  - oily scalp/dandruff/hairfall (n=22) → BBlunt Intense Moisture Hair Kit (0.67)
  - uneven skin texture (n=19) → Derma Co Go-To Regimen (0.68)
  - pigmentation/dark spots (n=11) → Mamaearth Bye Bye Dark Circles (0.63)
  - dry sensitive skin (n=9) → Dr. Sheth's Skin Brightening (0.58)

### Layer 3: Angle Generation — `layer3/`
- `angle_generation.py` — reads `data/insights.json`, generates 3-5 ad angles per theme using Gemini Pro
- **Not yet executed.** Run it after Layer 1 completes:
  ```bash
  cd "/Users/diyasaraf/Documents/Claude/Projects/Meta ad generation"
  venv/bin/python3 layer3/angle_generation.py
  ```
- Output: `data/angles.json` with hook, visual_brief, emotion_arc, format, anchored_sub_pain, matched_product, rationale per angle

### Project settings — `.claude/settings.json`
Allowlist on Bash/Edit/Write/Read/WebFetch within this project. Deny on git push, hard reset, rm -rf root/home. Created so the user could go to sleep without approving every tool call.

---

## What's blocked or pending

### TRIBE v2 install — BLOCKED on PyPI network issues
- `vendor/tribev2/` cloned from facebookresearch/tribev2
- `tribe-venv/` created on Python 3.12 (TRIBE pins old `neuralset==0.0.2` which won't have wheels for 3.14)
- Multiple install attempts failed with `Connection reset by peer` and timeouts fetching setuptools from PyPI
- HF page confirms: **NO HF token needed for inference** (Llama-3.2 access only required for training)
- Recommended retry path: `tribe-venv/bin/pip install --no-build-isolation -e ./vendor/tribev2` after setuptools is in
- TRIBE is Layer 3.5 — not blocking Layers 1/2/3 which can be built without it

### Wan 2.1 — install attempted, also network-dependent
- `wan-venv/` created
- Same setuptools blocker as TRIBE
- Even if installed, inference is slow on Mac M-series (~10-20 min per 720p clip on MPS/CPU)
- Wan 2.1 1.3B Turbo is the lightest variant to try

### Layer 2: Competitor Signals — needs human seed data
- Meta Ads Library API has limited creative access
- Plan: 50 manually-curated competitor ads from the user, then build FAISS hook index
- **NOT auto-runnable.** User needs to provide ad samples first.

### Layer 4: Video Generation — manual workflow
- ArtCraft is GUI-only Rust desktop app, can be built but not used autonomously
- Wan 2.1 image-to-video, slow on this hardware
- Document the workflow, don't try to fully automate tonight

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

## When user resumes — first message to send them

> "Welcome back. Layer 1 [completed/still running/failed — check]. Layer 3 angle generator is built and ready. TRIBE install blocked on PyPI network, retry suggested. Read OVERNIGHT_PICKUP.md for full state, then tell me what to tackle first: (a) run Layer 3 angles, (b) retry TRIBE install, (c) Layer 2 with seed data, or (d) something else?"
