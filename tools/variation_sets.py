from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from graph_models import compare_models, list_graphable_ads, build_graph_model

ROOT = Path(__file__).parent.parent
APPROVED_PLANS_PATH = ROOT / "data" / "approved_generation_plans.jsonl"
GENERATED_ADS_DIR = ROOT / "data" / "generated_ads"
VARIATION_SETS_PATH = ROOT / "data" / "variation_sets.json"


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def build_metadata_for_stem(stem: str) -> tuple[dict | None, Path | None]:
    for suffix in [".build.json", ".build.preview.json"]:
        path = GENERATED_ADS_DIR / f"{stem}{suffix}"
        if path.exists():
            return load_json(path, None), path
    return None, None


def build_variation_sets(refresh: bool = True) -> list[dict]:
    graphable_ads = [row for row in list_graphable_ads() if row.get("kind") == "our_ad"]
    plans = load_jsonl(APPROVED_PLANS_PATH)
    grouped: dict[str, list[dict]] = {}
    for row in graphable_ads:
        category = row.get("category") or "unknown"
        grouped.setdefault(category, []).append(row)

    variation_sets = []
    for category, members in sorted(grouped.items()):
        if len(members) < 2:
            continue
        members = sorted(members, key=lambda row: row["ad_id"])
        base = members[0]
        base_model = build_graph_model(base["ad_id"], refresh=refresh)
        comparisons = []
        for member in members[1:]:
            member_model = build_graph_model(member["ad_id"], refresh=refresh)
            comparison = {
                "ad_id": member["ad_id"],
                "label": member.get("label"),
                "memory": compare_models(base_model, member_model, "memory").get("strongest_win"),
                "attention": compare_models(base_model, member_model, "attention").get("strongest_win"),
                "intent": compare_models(base_model, member_model, "intent").get("strongest_win"),
            }
            comparisons.append(comparison)

        best_for_memory = max(
            comparisons,
            key=lambda row: (row.get("memory") or {}).get("gap", float("-inf")),
            default=None,
        )
        best_for_attention = max(
            comparisons,
            key=lambda row: (row.get("attention") or {}).get("gap", float("-inf")),
            default=None,
        )
        best_for_intent = max(
            comparisons,
            key=lambda row: (row.get("intent") or {}).get("gap", float("-inf")),
            default=None,
        )

        member_details = []
        for member in members:
            build_meta, build_meta_path = build_metadata_for_stem(member["ad_id"])
            related_plan = next((p for p in reversed(plans) if p.get("execution_variant_id") == member["ad_id"]), None)
            member_details.append({
                "ad_id": member["ad_id"],
                "label": member.get("label"),
                "graph_model_path": str((ROOT / "data" / "graph_models" / f"{member['ad_id']}.json").resolve()),
                "build_metadata_path": str(build_meta_path.resolve()) if build_meta_path else None,
                "plan_id": related_plan.get("plan_id") if related_plan else None,
                "selected_visual_angle_variant_ids": related_plan.get("selected_visual_angle_variant_ids", []) if related_plan else [],
            })

        variation_sets.append({
            "variation_set_id": f"vset-{category}",
            "category": category,
            "base_ad_id": base["ad_id"],
            "base_label": base.get("label"),
            "member_ad_ids": [member["ad_id"] for member in members],
            "members": member_details,
            "best_for_memory": best_for_memory.get("ad_id") if best_for_memory else None,
            "best_for_attention": best_for_attention.get("ad_id") if best_for_attention else None,
            "best_for_intent": best_for_intent.get("ad_id") if best_for_intent else None,
            "comparisons": comparisons,
        })

    if not variation_sets and len(graphable_ads) >= 2:
        members = sorted(graphable_ads, key=lambda row: row["ad_id"])
        base = members[0]
        base_model = build_graph_model(base["ad_id"], refresh=refresh)
        comparisons = []
        for member in members[1:]:
            member_model = build_graph_model(member["ad_id"], refresh=refresh)
            comparisons.append({
                "ad_id": member["ad_id"],
                "label": member.get("label"),
                "memory": compare_models(base_model, member_model, "memory").get("strongest_win"),
                "attention": compare_models(base_model, member_model, "attention").get("strongest_win"),
                "intent": compare_models(base_model, member_model, "intent").get("strongest_win"),
            })

        member_details = []
        for member in members:
            build_meta, build_meta_path = build_metadata_for_stem(member["ad_id"])
            related_plan = next((p for p in reversed(plans) if p.get("execution_variant_id") == member["ad_id"]), None)
            member_details.append({
                "ad_id": member["ad_id"],
                "label": member.get("label"),
                "graph_model_path": str((ROOT / "data" / "graph_models" / f"{member['ad_id']}.json").resolve()),
                "build_metadata_path": str(build_meta_path.resolve()) if build_meta_path else None,
                "plan_id": related_plan.get("plan_id") if related_plan else None,
                "selected_visual_angle_variant_ids": related_plan.get("selected_visual_angle_variant_ids", []) if related_plan else [],
            })

        variation_sets.append({
            "variation_set_id": "vset-exploratory-generated",
            "category": "mixed-generated",
            "base_ad_id": base["ad_id"],
            "base_label": base.get("label"),
            "member_ad_ids": [member["ad_id"] for member in members],
            "members": member_details,
            "best_for_memory": max(comparisons, key=lambda row: (row.get("memory") or {}).get("gap", float("-inf")), default={}).get("ad_id"),
            "best_for_attention": max(comparisons, key=lambda row: (row.get("attention") or {}).get("gap", float("-inf")), default={}).get("ad_id"),
            "best_for_intent": max(comparisons, key=lambda row: (row.get("intent") or {}).get("gap", float("-inf")), default={}).get("ad_id"),
            "comparisons": comparisons,
        })

    VARIATION_SETS_PATH.write_text(json.dumps({
        "source": "graph_models + approved plans + build metadata",
        "variation_sets": variation_sets,
    }, indent=2, ensure_ascii=False))
    return variation_sets
