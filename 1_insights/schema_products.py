"""
Load enriched product representations from the Schema writer DB
(/Users/diyasaraf/Documents/Claude/Projects/Schema writer/output/schemas.db).

Each product gets a richer text doc for embedding:
  name + category + audience + problem_graph + ingredient_benefits + claims

This is much richer than the FAQ pipeline's shallow `name + description[:300]`.
Better signal for theme→product semantic matching.

Usage:
  from schema_products import load_schema_products
  products = load_schema_products()
  # → list of {brand, name, text, schema_id}
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

SCHEMA_DB = Path("/Users/diyasaraf/Documents/Claude/Projects/Schema writer/output/schemas.db")

# Brand-name normalization (Schema DB uses lowercase short forms)
SCHEMA_TO_BRAND = {
    "mamaearth":   "Mamaearth",
    "aqualogica":  "Aqualogica",
    "thedermaco":  "The Derma Co",
    "drsheths":    "Dr. Sheth's",
    "bblunt":      "BBlunt",
}


def _extract_product_text(schema: dict) -> dict:
    """Walk the JSON-LD @graph and extract the rich product representation."""
    fields = {
        "name": "",
        "category": "",
        "description": "",
        "audience": [],
        "problems_solved": [],
        "ingredient_benefits": [],
        "keywords": [],
        "claims": [],
    }
    graph = schema.get("@graph", [])
    for item in graph:
        if item.get("@type") not in ("Product", "ProductGroup"):
            continue

        fields["name"] = item.get("name", "")
        fields["category"] = item.get("category", "")
        fields["description"] = (item.get("description") or "")[:300]

        # Audience
        for aud in item.get("audience", []):
            t = aud.get("audienceType")
            if t:
                fields["audience"].append(str(t))

        # Problem graph
        for pg in item.get("ex:problemGraph", []):
            problem = pg.get("problem")
            solution = pg.get("solution")
            if problem and solution:
                fields["problems_solved"].append(f"{problem} → {solution}")

        # Ingredient benefits
        for ib in item.get("ex:ingredientBenefitGraph", []):
            ingredient = ib.get("ingredient")
            mechanism = ib.get("mechanism")
            if ingredient and mechanism:
                fields["ingredient_benefits"].append(f"{ingredient}: {mechanism}")

        # Keywords
        kws = item.get("keywords", [])
        if isinstance(kws, list):
            fields["keywords"] = [str(k) for k in kws[:10]]

        # Boolean claims (cruelty-free, paraben-free, etc.)
        for claim_key in ["cruelty-free", "dermatologist-tested", "fragranceFree",
                          "hypoallergenic", "non-comedogenic", "paraben-free",
                          "organic", "vegan", "sulfate-free"]:
            if item.get(claim_key) is True:
                fields["claims"].append(claim_key)

        break    # take the first Product entity
    return fields


def _format_for_embedding(fields: dict, brand: str) -> str:
    """Build a single text doc for sentence-transformers embedding."""
    parts = [f"{brand} {fields['name']}"]
    if fields["category"]:
        parts.append(f"Category: {fields['category']}.")
    if fields["audience"]:
        parts.append(f"For: {', '.join(fields['audience'])}.")
    if fields["problems_solved"]:
        parts.append("Solves: " + " | ".join(fields["problems_solved"][:5]))
    if fields["ingredient_benefits"]:
        parts.append("Active ingredients: " + " | ".join(fields["ingredient_benefits"][:4]))
    if fields["claims"]:
        parts.append(f"Claims: {', '.join(fields['claims'])}.")
    if fields["keywords"]:
        parts.append("Keywords: " + ", ".join(fields["keywords"][:6]))
    if fields["description"]:
        parts.append(fields["description"][:200])
    return " ".join(parts)


def load_schema_products() -> list[dict]:
    """Load all products from the Schema writer DB with rich text representations."""
    if not SCHEMA_DB.exists():
        return []

    conn = sqlite3.connect(SCHEMA_DB)
    rows = conn.execute(
        "SELECT id, brand, handle, product_name, schema FROM schemas"
    ).fetchall()
    conn.close()

    products = []
    for row in rows:
        sid, brand_key, handle, product_name, schema_json = row
        try:
            schema = json.loads(schema_json)
        except Exception:
            continue
        fields = _extract_product_text(schema)
        if not fields["name"]:
            fields["name"] = product_name or handle
        brand = SCHEMA_TO_BRAND.get(brand_key.lower(), brand_key)
        products.append({
            "schema_id":   sid,
            "brand":       brand,
            "handle":      handle,
            "name":        fields["name"],
            "category":    fields["category"],
            "text":        _format_for_embedding(fields, brand),
            "audience":    fields["audience"],
            "problems":    fields["problems_solved"],
            "ingredients": fields["ingredient_benefits"],
            "claims":      fields["claims"],
        })
    return products


if __name__ == "__main__":
    products = load_schema_products()
    print(f"Loaded {len(products)} products from Schema DB")
    if products:
        print("\nSample (first product):")
        p = products[0]
        for k, v in p.items():
            print(f"  {k}: {str(v)[:150]}")
