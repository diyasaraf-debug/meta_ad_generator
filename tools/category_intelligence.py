from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from graph_models import METRIC_DEFS, build_graph_model, list_graphable_ads

ROOT = Path(__file__).parent.parent
COMPETITOR_ANALYSIS_PATH = ROOT / "data" / "competitor_creative_analysis.json"
EXECUTION_LIBRARY_PATH = ROOT / "data" / "execution_variant_library.json"


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def load_competitor_analysis() -> list[dict]:
    return load_json(COMPETITOR_ANALYSIS_PATH, [])


def load_execution_library() -> list[dict]:
    return load_json(EXECUTION_LIBRARY_PATH, {}).get("variants", [])


def _top_labels(counter: Counter, n: int = 3) -> list[str]:
    return [label for label, _count in counter.most_common(n) if label not in (None, "", "none", "unclear", "mixed")]


def _nuance_from_counts(name: str, counter: Counter) -> str | None:
    values = [(k, v) for k, v in counter.most_common(3) if k not in (None, "", "none", "unclear")]
    if len(values) < 2:
        return None
    first, second = values[0], values[1]
    if second[1] / max(first[1], 1) > 0.65:
        return f"{name} is not one-size-fits-all here: both `{first[0]}` and `{second[0]}` appear often."
    return None


def build_category_summaries() -> list[dict]:
    rows = [
        row for row in load_competitor_analysis()
        if row.get("creative_analysis") and "_error" not in row.get("creative_analysis", {})
    ]
    execution_library = load_execution_library()
    graphable = {row["ad_id"] for row in list_graphable_ads() if row.get("kind") == "competitor"}

    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        category = row.get("creative_analysis", {}).get("category", "other")
        grouped[category].append(row)

    summaries = []
    for category, items in sorted(grouped.items()):
        intent_counter = Counter()
        copy_counter = Counter()
        register_counter = Counter()
        hook_counter = Counter()
        voice_counter = Counter()
        music_counter = Counter()
        cut_counter = Counter()
        graph_models = []
        example_signals = []

        for row in items:
            ca = row["creative_analysis"]
            intent_counter.update([ca.get("intent", "unknown")])
            copy_counter.update([ca.get("copy_structure", "unknown")])
            register_counter.update([ca.get("production_register", "unknown")])
            hook_counter.update([ca.get("hook", {}).get("composition", "unknown")])
            voice_counter.update([ca.get("voice", {}).get("tone", "unknown")])
            music_counter.update([ca.get("music", {}).get("energy", "unknown")])
            cut_counter.update([ca.get("cuts", {}).get("style", "unknown")])
            if ca.get("winning_signals"):
                example_signals.append(ca["winning_signals"])
            if row.get("library_id") in graphable:
                try:
                    graph_models.append(build_graph_model(row["library_id"]))
                except Exception:
                    pass

        execution_variants = [variant for variant in execution_library if variant.get("category") == category]
        what_works = []
        for variant in execution_variants[:3]:
            for pattern in variant.get("winning_patterns", [])[:2]:
                what_works.append(pattern)
        if not what_works:
            top_copy = _top_labels(copy_counter, 1)
            top_register = _top_labels(register_counter, 1)
            top_hook = _top_labels(hook_counter, 1)
            if top_copy:
                what_works.append(f"`{top_copy[0]}` is the most common copy structure in this category.")
            if top_register:
                what_works.append(f"`{top_register[0]}` is the dominant production register.")
            if top_hook:
                what_works.append(f"`{top_hook[0]}` is the most repeated hook composition.")

        nuances = []
        for label, counter in [
            ("copy structure", copy_counter),
            ("production register", register_counter),
            ("hook composition", hook_counter),
            ("voice tone", voice_counter),
            ("music energy", music_counter),
            ("cut style", cut_counter),
        ]:
            nuance = _nuance_from_counts(label, counter)
            if nuance:
                nuances.append(nuance)

        graph_highlights = {}
        for metric in METRIC_DEFS:
            metric_peaks = []
            for model in graph_models:
                metric_peaks.extend(model.get("summaries", {}).get(metric, {}).get("peaks", [])[:1])
            metric_peaks = sorted(metric_peaks, key=lambda row: row.get("delta_vs_baseline", 0), reverse=True)
            if metric_peaks:
                graph_highlights[metric] = metric_peaks[:2]

        summaries.append({
            "category": category,
            "n_ads": len(items),
            "intent_distribution": dict(intent_counter.most_common()),
            "dominant_patterns": {
                "copy_structure": _top_labels(copy_counter),
                "production_register": _top_labels(register_counter),
                "hook_composition": _top_labels(hook_counter),
                "voice_tone": _top_labels(voice_counter),
                "music_energy": _top_labels(music_counter),
                "cut_style": _top_labels(cut_counter),
            },
            "what_works": what_works[:6],
            "exceptions": nuances[:4],
            "example_signals": example_signals[:3],
            "graph_highlights": graph_highlights,
            "n_graph_backed_ads": len(graph_models),
        })
    return summaries
