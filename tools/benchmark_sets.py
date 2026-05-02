from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from graph_models import METRIC_DEFS, build_graph_model, list_graphable_ads

ROOT = Path(__file__).parent.parent
BENCHMARK_SETS_PATH = ROOT / "data" / "benchmark_sets.json"


def build_benchmark_sets(refresh: bool = True) -> dict:
    graphable = list_graphable_ads()
    competitors = [row for row in graphable if row.get("kind") == "competitor"]
    ours = [row for row in graphable if row.get("kind") == "our_ad"]
    grouped_competitors: dict[str, list[dict]] = defaultdict(list)
    grouped_ours: dict[str, list[dict]] = defaultdict(list)

    for row in competitors:
        grouped_competitors[row.get("category") or "unknown"].append(row)
    for row in ours:
        grouped_ours[row.get("category") or "unknown"].append(row)

    categories = sorted(set(grouped_competitors) | set(grouped_ours))
    sets = []
    for category in categories:
        competitor_rows = sorted(grouped_competitors.get(category, []), key=lambda row: row["ad_id"])
        our_rows = sorted(grouped_ours.get(category, []), key=lambda row: row["ad_id"])
        benchmark_curves = {}
        best_competitor_by_metric = {}
        benchmark_ready = len(competitor_rows) >= 2

        if benchmark_ready:
            competitor_models = [build_graph_model(row["ad_id"], refresh=refresh) for row in competitor_rows]
            for metric in METRIC_DEFS:
                timeline_len = len(competitor_models[0].get("timeline", []))
                benchmark_curves[metric] = [
                    round(sum(model["timeline"][i][metric] for model in competitor_models) / len(competitor_models), 2)
                    for i in range(timeline_len)
                ]
                best_model = max(
                    competitor_models,
                    key=lambda model: max((point[metric] for point in model.get("timeline", [])), default=float("-inf")),
                )
                best_competitor_by_metric[metric] = {
                    "ad_id": best_model["ad_id"],
                    "label": best_model.get("label"),
                }

        sets.append({
            "category": category,
            "benchmark_ready": benchmark_ready,
            "n_competitor_ads": len(competitor_rows),
            "n_our_ads": len(our_rows),
            "competitor_ad_ids": [row["ad_id"] for row in competitor_rows],
            "our_ad_ids": [row["ad_id"] for row in our_rows],
            "benchmark_curves": benchmark_curves,
            "best_competitor_by_metric": best_competitor_by_metric,
            "status": (
                "ready"
                if benchmark_ready
                else "blocked_missing_competitor_tribe_coverage"
            ),
        })

    payload = {
        "source": "graph_models grouped by category",
        "benchmark_sets": sets,
    }
    BENCHMARK_SETS_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    return payload
