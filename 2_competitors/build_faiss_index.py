"""
Layer 2 post-processing: turn scraped competitor ads into a FAISS hook index.

Reads data/competitor_ads.json, embeds each ad's hook (first 80 chars) using
all-MiniLM-L6-v2, and builds a FAISS L2-normalized index. The index is used
by Layer 3 to score angle novelty (1 - max_cosine_similarity to any
competitor hook).

Output:
  - data/competitor_hooks.faiss     (FAISS index file)
  - data/competitor_hooks_meta.json (one record per index row: brand, hook, format, active)

USAGE:
  venv/bin/python3 2_competitors/build_faiss_index.py
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

INPUT_PATH = Path(__file__).parent.parent / "data" / "competitor_ads.json"
INDEX_PATH = Path(__file__).parent.parent / "data" / "competitor_hooks.faiss"
META_PATH = Path(__file__).parent.parent / "data" / "competitor_hooks_meta.json"


def main():
    if not INPUT_PATH.exists():
        raise SystemExit(f"Run scraper first — {INPUT_PATH} missing")

    ads = json.loads(INPUT_PATH.read_text())
    if not ads:
        raise SystemExit("Scraped ads file is empty")

    # Dedupe by (brand, hook) to drop near-identical creative duplicates
    seen = set()
    unique = []
    for a in ads:
        key = (a.get("brand", ""), a.get("hook", "").strip().lower())
        if key in seen or not key[1]:
            continue
        seen.add(key)
        unique.append(a)
    print(f"Total ads: {len(ads)} → {len(unique)} unique hooks after dedup")

    from sentence_transformers import SentenceTransformer
    import faiss

    model = SentenceTransformer("all-MiniLM-L6-v2")
    hooks = [a["hook"] for a in unique]
    print(f"Embedding {len(hooks)} hooks ...")
    emb = model.encode(hooks, batch_size=128, show_progress_bar=True).astype("float32")
    faiss.normalize_L2(emb)

    index = faiss.IndexFlatIP(emb.shape[1])  # cosine sim via inner product on normalized vectors
    index.add(emb)
    faiss.write_index(index, str(INDEX_PATH))

    meta = [
        {"brand": a.get("brand"), "hook": a.get("hook"), "format": a.get("format"),
         "active": a.get("active"), "library_id": a.get("library_id")}
        for a in unique
    ]
    META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    print(f"Saved → {INDEX_PATH} ({len(meta)} hooks) + {META_PATH}")


if __name__ == "__main__":
    main()
