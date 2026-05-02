"""
Layer 1: Insight Mining
"""

import json
import re
import sqlite3
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
from common.tracing import hash_input, log_event, new_trace_id, timed  # noqa: E402

from common.gemini_text import generate  # noqa: E402

DB_PATH = "/Users/diyasaraf/Documents/Claude/Projects/FAQ content pipeline/data/bpc_pipeline.db"
OUT_PATH = Path(__file__).parent.parent / "data" / "insights.json"

BATCH_SIZE = 50      # texts per Gemini call
TOP_N = 30           # max pain point buckets to output
MIN_CLUSTER_SIZE = 5 # discard tiny clusters



# ── 1. Load data ──────────────────────────────────────────────────────────────

def load_text_units(db_path: str) -> list[dict]:
    """Flatten posts + comments into individual text units."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT post_id, subreddit, title, description, comments_json, post_score "
        "FROM reddit_posts"
    ).fetchall()
    conn.close()

    units = []
    for row in rows:
        post = dict(row)
        body = f"{post['title'] or ''} {post['description'] or ''}".strip()
        if len(body) > 40:
            units.append({
                "post_id": post["post_id"],
                "subreddit": post["subreddit"],
                "text": body,
                "score": post["post_score"] or 0,
            })
        try:
            comments = json.loads(post["comments_json"] or "[]")
        except Exception:
            comments = []
        for c in comments:
            text = (c.get("text") or "").strip()
            if len(text) > 40:
                units.append({
                    "post_id": post["post_id"],
                    "subreddit": post["subreddit"],
                    "text": text,
                    "score": c.get("score", 0) or 0,
                })
    return units


# ── 1b. Drop reference / textbook content before sending to Gemini ────────────

REFERENCE_PATTERNS = [
    re.compile(r"\[\d+\]"),                        # [1], [42] citations
    re.compile(r"\bet al\.?", re.IGNORECASE),      # academic citations
    re.compile(r"\bpubmed\b", re.IGNORECASE),
    re.compile(r"\bdoi[:\s]", re.IGNORECASE),
    re.compile(r"^\s*source\s*:", re.IGNORECASE | re.MULTILINE),
    re.compile(r"&gt;|^>", re.MULTILINE),          # Reddit blockquote markers
    re.compile(r"\bint j\b|\bj cosmet\b", re.IGNORECASE),  # journal abbreviations
]

def is_reference_content(text: str) -> bool:
    if len(text) > 1500:
        return True
    hits = sum(1 for pat in REFERENCE_PATTERNS if pat.search(text))
    return hits >= 2  # multiple signals = likely reference material


def filter_user_voice(units: list[dict]) -> list[dict]:
    return [u for u in units if not is_reference_content(u["text"])]


# ── 2. Extract concerns via Gemini Flash ──────────────────────────────────────

EXTRACT_SYSTEM = (
    "You extract personal skincare/haircare frustrations from Reddit text. "
    "ONLY count it as a concern if the text is a real person describing their own experience. "
    "Return null if the text is: a textbook excerpt, research paper citation, dermatology reference, "
    "expert explanation, product description, or general educational content — even if it mentions skin/hair issues. "
    "We want lived user pain, not encyclopedic content. "
    "Return ONLY a JSON array. No markdown. No explanation."
)

EXTRACT_PROMPT_TEMPLATE = """\
For each text, extract the user's personal skincare/haircare frustration as a short string (under 10 words).
Return null if the text is reference material, research, expert citation, or not a personal complaint.

TEXTS:
{texts}
"""


def extract_concerns_batch(units: list[dict], trace_id: str | None = None) -> list[str | None]:
    texts_block = "\n".join(
        f"{i+1}. {u['text'][:300]}" for i, u in enumerate(units)
    )
    prompt = EXTRACT_PROMPT_TEMPLATE.format(texts=texts_block)
    with timed("layer1.extract_batch", trace_id=trace_id,
               batch_size=len(units), input_hash=hash_input(prompt)) as ev:
        result = generate({
            "system": EXTRACT_SYSTEM,
            "prompt": prompt,
            "prefer_flash": True,
            "response_mime_type": "application/json",
        })
        if not result.get("ok"):
            ev.set(success=False, error="generate_returned_not_ok")
            return [None] * len(units)
        try:
            concerns = json.loads(result["text"])
            if not isinstance(concerns, list):
                ev.set(success=False, error="non_list_response")
                return [None] * len(units)
            concerns = (concerns + [None] * len(units))[: len(units)]
            non_null = sum(1 for c in concerns if c)
            ev.set(success=True, non_null=non_null, null=len(units) - non_null)
            return concerns
        except Exception:
            ev.set(success=False, error="json_parse_failed", fallback_used="all_null")
            return [None] * len(units)


CHECKPOINT_PATH = Path(__file__).parent.parent / "data" / "enriched_units.json"
CHECKPOINT_EVERY = 1000  # save extraction progress every N units


def extract_all_concerns(units: list[dict], resume: bool = True, trace_id: str | None = None) -> list[dict]:
    """Run Gemini Flash over all units. Checkpoints to disk every CHECKPOINT_EVERY units.
    On resume=True, reads {enriched, next_idx} from CHECKPOINT_PATH and continues from next_idx."""
    enriched: list[dict] = []
    start_idx = 0

    if resume and CHECKPOINT_PATH.exists():
        try:
            cached = json.loads(CHECKPOINT_PATH.read_text())
            enriched = cached.get("enriched", [])
            start_idx = cached.get("next_idx", 0)
            print(f"  Resuming from checkpoint: {len(enriched)} concerns saved, next_idx={start_idx}/{len(units)}")
        except Exception as e:
            print(f"  Checkpoint load failed ({e}), starting fresh")
            enriched = []
            start_idx = 0

    total = len(units)
    last_ckpt = start_idx
    for i in range(start_idx, total, BATCH_SIZE):
        batch = units[i : i + BATCH_SIZE]
        concerns = extract_concerns_batch(batch, trace_id=trace_id)
        for unit, concern in zip(batch, concerns):
            if concern and isinstance(concern, str) and len(concern.strip()) > 3:
                enriched.append({**unit, "concern": concern.strip()})
        print(f"  Extracted {min(i + BATCH_SIZE, total)}/{total}", end="\r")
        time.sleep(0.3)

        if (i + BATCH_SIZE) - last_ckpt >= CHECKPOINT_EVERY:
            CHECKPOINT_PATH.parent.mkdir(parents=True, exist_ok=True)
            CHECKPOINT_PATH.write_text(json.dumps({
                "enriched": enriched,
                "next_idx": i + BATCH_SIZE,
            }, ensure_ascii=False))
            last_ckpt = i + BATCH_SIZE

    # Final checkpoint
    CHECKPOINT_PATH.parent.mkdir(parents=True, exist_ok=True)
    CHECKPOINT_PATH.write_text(json.dumps({
        "enriched": enriched,
        "next_idx": total,
    }, ensure_ascii=False))
    print()
    return enriched


# ── 3. Cluster concerns by semantic similarity ────────────────────────────────

def cluster_concerns(enriched: list[dict]) -> tuple[dict[int, list[dict]], dict[int, np.ndarray]]:
    """Cluster concerns and return (clusters, embeddings_array_aligned_to_enriched)."""
    from sentence_transformers import SentenceTransformer
    from sklearn.cluster import AgglomerativeClustering

    concerns = [e["concern"] for e in enriched]
    print(f"  Embedding {len(concerns)} extracted concerns ...")
    model = SentenceTransformer("all-MiniLM-L6-v2")
    embeddings = model.encode(concerns, batch_size=128, show_progress_bar=False)

    # Normalize for cosine similarity
    norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
    embeddings = embeddings / (norms + 1e-9)

    print("  Clustering (fine-grained sub-pains) ...")
    clustering = AgglomerativeClustering(
        n_clusters=None,
        distance_threshold=0.35,  # tight — distinct sub-pains
        metric="cosine",
        linkage="average",
    )
    labels = clustering.fit_predict(embeddings)

    clusters: dict[int, list[dict]] = defaultdict(list)
    cluster_indices: dict[int, list[int]] = defaultdict(list)
    for idx, (item, label) in enumerate(zip(enriched, labels)):
        clusters[label].append(item)
        cluster_indices[label].append(idx)

    # Centroids: mean-pooled normalized embeddings per cluster
    centroids: dict[int, np.ndarray] = {}
    for label, idxs in cluster_indices.items():
        c = embeddings[idxs].mean(axis=0)
        c = c / (np.linalg.norm(c) + 1e-9)
        centroids[label] = c

    return clusters, centroids


# ── 3a. Second-pass: group sub-clusters into core themes ─────────────────────

THEME_DISTANCE = 0.55  # looser than sub-cluster threshold


def group_into_themes(
    clusters: dict[int, list[dict]],
    centroids: dict[int, np.ndarray],
) -> tuple[dict[int, list[int]], dict[int, np.ndarray]]:
    """Cluster sub-cluster centroids → themes.
    Returns: theme_id → [sub_cluster_ids], theme_id → theme_centroid."""
    from sklearn.cluster import AgglomerativeClustering

    cluster_ids = list(centroids.keys())
    if len(cluster_ids) <= 1:
        return ({0: cluster_ids}, {0: list(centroids.values())[0]}) if centroids else ({}, {})

    centroid_matrix = np.array([centroids[cid] for cid in cluster_ids])

    print("  Grouping sub-clusters into themes ...")
    theme_clustering = AgglomerativeClustering(
        n_clusters=None,
        distance_threshold=THEME_DISTANCE,
        metric="cosine",
        linkage="average",
    )
    theme_labels = theme_clustering.fit_predict(centroid_matrix)

    theme_groups: dict[int, list[int]] = defaultdict(list)
    for cid, tlabel in zip(cluster_ids, theme_labels):
        theme_groups[int(tlabel)].append(cid)

    # Theme centroids: weighted by sub-cluster size
    theme_centroids: dict[int, np.ndarray] = {}
    for tlabel, cids in theme_groups.items():
        weights = np.array([len(clusters[cid]) for cid in cids])
        sub_centroids = np.array([centroids[cid] for cid in cids])
        weighted = (sub_centroids * weights[:, None]).sum(axis=0) / weights.sum()
        theme_centroids[tlabel] = weighted / (np.linalg.norm(weighted) + 1e-9)

    return dict(theme_groups), theme_centroids


THEME_LABEL_SYSTEM = (
    "You name the core theme behind a set of related Indian-user skincare/haircare frustrations. "
    "Output 2-4 plain words. No punctuation, no marketing language."
)

THEME_LABEL_PROMPT = """\
These are different sub-pains all relating to the same underlying skincare/haircare theme:

{sub_pains}

Name the umbrella theme in 2-4 plain words.
Examples: "dry dehydrated skin", "acne scars dark spots", "oily greasy hair",
"sunscreen issues", "frizzy damaged hair", "dull tired skin"

Return only the theme name. No quotes. No prefix.
"""


def label_theme(sub_pain_lines: list[str], trace_id: str | None = None) -> str:
    block = "\n".join(f"- {s}" for s in sub_pain_lines)
    with timed("layer1.label_theme", trace_id=trace_id, n_sub_pains=len(sub_pain_lines)) as ev:
        result = _generate_with_retry({
            "system": THEME_LABEL_SYSTEM,
            "prompt": THEME_LABEL_PROMPT.format(sub_pains=block),
            "model": "gemini-3.1-pro-preview",
        })
        if result.get("ok"):
            ev.set(success=True)
            return result.get("text", "").strip().lower()
        ev.set(success=False, fallback_used="first_subpain_words")
        if sub_pain_lines:
            words = sub_pain_lines[0].split()[:4]
            return " ".join(w.lower().strip(".,!?;") for w in words)
        return "unnamed theme"


# ── 3b. Product embeddings + brand fit (cosine similarity) ────────────────────

PRODUCT_EMBED_CACHE = Path(__file__).parent.parent / "data" / "product_embeddings.npz"
FIT_THRESHOLD = 0.40   # min cosine sim to count as a fit
TOP_K_PRODUCTS = 5     # products to attach per insight


def load_products() -> list[dict]:
    """Merge two sources:
    1. Schema DB (rich: problems, audience, ingredients, claims) — 148 products
    2. FAQ pipeline products table (shallow: name + description) — 1,510 products
    Schema-DB rows take precedence; FAQ rows fill the gap for SKUs not in Schema DB.
    """
    # 1. Schema DB (rich representations)
    schema_products = []
    try:
        from schema_products import load_schema_products
        schema_products = load_schema_products()
    except Exception as e:
        print(f"  [warn] Schema DB unavailable: {e}")

    schema_by_handle = set()
    for p in schema_products:
        schema_by_handle.add(f"{p['brand']}::{(p.get('handle') or '').lower()}")

    # 2. FAQ pipeline (broader coverage, shallow info)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT brand, name, description, handle FROM products"
    ).fetchall()
    conn.close()
    faq_products = []
    for r in rows:
        key = f"{r['brand']}::{(r['handle'] or r['name'] or '').lower()}"
        if key in schema_by_handle:
            continue   # Schema DB has richer version
        text = f"{r['name']}. {(r['description'] or '')[:300]}"
        faq_products.append({"brand": r["brand"], "name": r["name"], "text": text})

    print(f"  Products: {len(schema_products)} from Schema DB (rich) + "
          f"{len(faq_products)} from FAQ DB (shallow) = {len(schema_products)+len(faq_products)} total")
    return schema_products + faq_products


def embed_products(model) -> tuple[list[dict], np.ndarray]:
    if PRODUCT_EMBED_CACHE.exists():
        cached = np.load(PRODUCT_EMBED_CACHE, allow_pickle=True)
        return list(cached["meta"]), cached["embeddings"]

    products = load_products()
    print(f"  Embedding {len(products)} products (one-time, cached) ...")
    texts = [p["text"] for p in products]
    embeddings = model.encode(texts, batch_size=128, show_progress_bar=False)
    norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
    embeddings = embeddings / (norms + 1e-9)

    PRODUCT_EMBED_CACHE.parent.mkdir(parents=True, exist_ok=True)
    np.savez(PRODUCT_EMBED_CACHE, meta=np.array(products, dtype=object), embeddings=embeddings)
    return products, embeddings


def score_brand_fit(
    cluster_centroid: np.ndarray,
    products: list[dict],
    product_embeddings: np.ndarray,
) -> list[dict]:
    """Returns top-K products by cosine similarity to the cluster centroid."""
    sims = product_embeddings @ cluster_centroid  # both already normalized
    top_idx = np.argsort(sims)[::-1][:TOP_K_PRODUCTS]
    return [
        {
            "brand": products[i]["brand"],
            "name": products[i]["name"],
            "score": round(float(sims[i]), 3),
        }
        for i in top_idx
    ]


# ── 4. Build insight records ──────────────────────────────────────────────────

LABEL_SYSTEM = (
    "You write consumer insights in the voice of an Indian layman, think in their dialect how they speak colloquially (20-35) "
    "casually venting about a skincare or haircare frustration but concreter pain points, non-ambiguous "
    "Plain, layman language. Not technical. Not clinical. The focus is identifying painpoints or benefits/things valued from skincare/haircare perspective - say painpoint is hairfall, benefit is thick hair like mother "
    "Match the natural register of the real quotes provided — don't force Hindi words "
    "or slang the actual users didn't use."
)

LABEL_PROMPT = """\
Real Reddit quotes from Indian users in this cluster:
{quotes}

Their underlying frustration in their own words. Write ONE line (15-22 words) that:
- Names the exact problem and what it costs them (time, money, attempts, looking bad, giving up)
- Sounds like one of these users actually said it — match THEIR voice, not a copywriter's voice
- Is plain and layman, not technical unless part of natural vocabulary  (no "post-inflammatory", "comedogenic", "actives")
- Avoids forced Hindi phrases unless the source quotes used them

BAD (too clinical):
"Users experience pigmentation that resists topical treatments."

BAD (forced Hindi):
"My kala daag refuses to leave despite using kapar serums."

GOOD (matches actual user register):
"dark spots from old pimples just don't go, every face wash either dries me out or breaks me out more"

Return only the insight sentence. No brand names. No quotes. No prefix.
"""


def _generate_with_retry(payload: dict, retries: int = 3, backoff: float = 5.0) -> dict:
    """Call generate() with exponential backoff on Pro 504/timeouts."""
    last_err = None
    for attempt in range(retries):
        try:
            result = generate(payload)
            if result.get("ok"):
                return result
            last_err = result.get("error") or result.get("text") or "unknown"
        except Exception as e:
            last_err = str(e)
        wait = backoff * (2 ** attempt)
        print(f"  retry {attempt+1}/{retries} after {wait:.0f}s ({last_err[:80] if isinstance(last_err, str) else last_err})")
        time.sleep(wait)
    return {"ok": False, "error": last_err, "text": ""}


def label_cluster(quotes: list[str], trace_id: str | None = None) -> str:
    quote_block = "\n".join(f'- "{q[:300]}"' for q in quotes[:5])
    with timed("layer1.label_cluster", trace_id=trace_id, n_quotes=len(quotes)) as ev:
        result = _generate_with_retry({
            "system": LABEL_SYSTEM,
            "prompt": LABEL_PROMPT.format(quotes=quote_block),
            "model": "gemini-3.1-pro-preview",
        })
        if result.get("ok"):
            ev.set(success=True)
            return result.get("text", "").strip()
        ev.set(success=False, fallback_used="first_quote_truncated", error=str(result.get("error"))[:200])
        return quotes[0][:120]


MIN_SUB_PAIN_SIZE = 2  # sub-clusters smaller than this don't deserve their own row inside a theme


def build_themed_insights(
    clusters: dict[int, list[dict]],
    theme_groups: dict[int, list[int]],
    theme_centroids: dict[int, np.ndarray],
    products: list[dict],
    product_embeddings: np.ndarray,
    trace_id: str | None = None,
) -> list[dict]:
    """Two-level output: themes → sub_pains → quotes."""
    total_units = sum(len(v) for v in clusters.values())
    themes_out = []

    # Sort themes by total member count
    theme_sizes = {
        tid: sum(len(clusters[cid]) for cid in cids)
        for tid, cids in theme_groups.items()
    }
    sorted_themes = sorted(theme_groups.items(), key=lambda kv: theme_sizes[kv[0]], reverse=True)

    rank = 0
    for tid, sub_cluster_ids in sorted_themes:
        if len(themes_out) >= TOP_N:
            break
        all_members = [m for cid in sub_cluster_ids for m in clusters[cid]]
        if len(all_members) < MIN_CLUSTER_SIZE:
            continue

        # Theme-level brand fit gate
        matched = score_brand_fit(theme_centroids[tid], products, product_embeddings)
        if not matched or matched[0]["score"] < FIT_THRESHOLD:
            continue

        # Build sub-pains (one per surviving sub-cluster, sorted by size)
        sub_pains_out = []
        sorted_subs = sorted(
            [(cid, clusters[cid]) for cid in sub_cluster_ids],
            key=lambda kv: len(kv[1]),
            reverse=True,
        )
        for cid, members in sorted_subs:
            if len(members) < MIN_SUB_PAIN_SIZE:
                continue
            top_quotes = sorted(members, key=lambda m: m["score"], reverse=True)[:6]
            user_voice = label_cluster([q["text"] for q in top_quotes], trace_id=trace_id)
            time.sleep(0.15)
            sub_pains_out.append({
                "sub_pain_id": f"sp-{cid:03d}",
                "user_voice": user_voice,
                "raw_themes": list(dict.fromkeys(m["concern"] for m in members))[:8],
                "cluster_size": len(members),
                "sample_quotes": [m["text"] for m in top_quotes],
            })

        if not sub_pains_out:
            continue

        rank += 1
        # Theme name from the sub_pain user_voice lines we just generated
        theme_name = label_theme([sp["user_voice"] for sp in sub_pains_out], trace_id=trace_id)
        time.sleep(0.15)

        themes_out.append({
            "theme_id": f"th-{rank:03d}",
            "core_theme": theme_name,
            "frequency_score": round(len(all_members) / max(total_units, 1), 4),
            "total_units": len(all_members),
            "subreddits": list({m["subreddit"] for m in all_members}),
            "matched_products": matched,
            "sub_pains": sub_pains_out,
        })

        # Incremental save — partial output survives a crash
        OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUT_PATH.write_text(json.dumps(themes_out[:TOP_N], indent=2, ensure_ascii=False))

    return themes_out[:TOP_N]


# ── 5. Main ───────────────────────────────────────────────────────────────────

def main():
    from sentence_transformers import SentenceTransformer

    trace_id = new_trace_id("1_insights")
    print(f"Layer 1: Insight Mining  [trace_id={trace_id}]\n")
    log_event("1_insights", "run_start", trace_id=trace_id, db_path=DB_PATH)

    units = load_text_units(DB_PATH)
    print(f"  {len(units)} text units loaded")

    units = filter_user_voice(units)
    log_event("1_insights", "units_loaded", trace_id=trace_id, total_units=len(units))
    print(f"  {len(units)} after dropping reference/textbook content\n")

    print("Stage 1: Extracting concerns (Gemini Flash) ...")
    enriched = extract_all_concerns(units, trace_id=trace_id)
    log_event("1_insights", "extraction_done", trace_id=trace_id, enriched=len(enriched))
    print(f"  {len(enriched)} units with concerns\n")

    print("Stage 2: Clustering (sub-pains) ...")
    clusters, centroids = cluster_concerns(enriched)
    print(f"  {len(clusters)} sub-clusters\n")

    print("Stage 2b: Grouping into themes ...")
    theme_groups, theme_centroids = group_into_themes(clusters, centroids)
    print(f"  {len(theme_groups)} themes\n")

    print("Stage 3: Embedding products + scoring brand fit ...")
    embed_model = SentenceTransformer("all-MiniLM-L6-v2")
    products, product_embeddings = embed_products(embed_model)
    print(f"  {len(products)} products indexed\n")

    print("Stage 4: Labelling sub-pains + themes (Gemini Pro voice-anchored, Flash for theme names) ...")
    themes = build_themed_insights(clusters, theme_groups, theme_centroids, products, product_embeddings, trace_id=trace_id)
    log_event("1_insights", "themes_built", trace_id=trace_id, theme_count=len(themes))
    print(f"  {len(themes)} themes survived brand-fit filter\n")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(themes, indent=2, ensure_ascii=False))
    print(f"Saved → {OUT_PATH}\n")

    print("Top themes:")
    for th in themes[:10]:
        top_match = th["matched_products"][0] if th["matched_products"] else None
        match_str = f" → {top_match['brand']} ({top_match['score']})" if top_match else ""
        print(f"\n[{th['theme_id']}] {th['core_theme']} (n={th['total_units']}){match_str}")
        for sp in th["sub_pains"][:5]:
            print(f"   • ({sp['cluster_size']}) {sp['user_voice']}")


if __name__ == "__main__":
    main()
