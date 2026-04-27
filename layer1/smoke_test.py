"""Smoke test Layer 1 on a random 500-unit sample with hierarchical themes."""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from insight_mining import (
    DB_PATH,
    build_themed_insights,
    cluster_concerns,
    embed_products,
    extract_all_concerns,
    filter_user_voice,
    group_into_themes,
    load_text_units,
)

SAMPLE_SIZE = 500
SEED = 42
OUT_PATH = Path(__file__).parent.parent / "data" / "insights_smoke.json"


def main():
    from sentence_transformers import SentenceTransformer

    print(f"Smoke test: random {SAMPLE_SIZE} units\n")
    units = filter_user_voice(load_text_units(DB_PATH))
    print(f"  Total user-voice units: {len(units)}")

    random.seed(SEED)
    sample = random.sample(units, min(SAMPLE_SIZE, len(units)))
    print(f"  Sampled: {len(sample)}\n")

    print("Stage 1: Extract concerns ...")
    enriched = extract_all_concerns(sample)
    print(f"  {len(enriched)} units with concerns\n")

    if len(enriched) < 5:
        print("Too few concerns — abort")
        return

    print("Stage 2: Cluster (sub-pains) ...")
    import insight_mining
    insight_mining.MIN_CLUSTER_SIZE = 3   # theme-level minimum
    insight_mining.MIN_SUB_PAIN_SIZE = 2  # sub-cluster minimum
    clusters, centroids = cluster_concerns(enriched)
    print(f"  {len(clusters)} sub-clusters\n")

    print("Stage 2b: Group into themes ...")
    theme_groups, theme_centroids = group_into_themes(clusters, centroids)
    print(f"  {len(theme_groups)} themes\n")

    print("Stage 3: Embed products + brand fit ...")
    embed_model = SentenceTransformer("all-MiniLM-L6-v2")
    products, product_embeddings = embed_products(embed_model)
    print(f"  {len(products)} products indexed\n")

    print("Stage 4: Label sub-pains + themes ...")
    themes = build_themed_insights(clusters, theme_groups, theme_centroids, products, product_embeddings)
    print(f"  {len(themes)} themes survived brand-fit filter\n")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(themes, indent=2, ensure_ascii=False))
    print(f"Saved → {OUT_PATH}\n")

    print("=" * 70)
    for th in themes[:5]:
        top_match = th["matched_products"][0] if th["matched_products"] else None
        match_str = f"  [{top_match['brand']} {top_match['score']}]" if top_match else ""
        print(f"\n[{th['theme_id']}] {th['core_theme'].upper()}  (n={th['total_units']}, freq={th['frequency_score']:.3f}){match_str}")
        for sp in th["sub_pains"][:5]:
            print(f"   • ({sp['cluster_size']}) {sp['user_voice']}")
        print(f"   Products:")
        for p in th["matched_products"][:3]:
            print(f"     - [{p['brand']}] {p['name'][:55]} ({p['score']})")


if __name__ == "__main__":
    main()
