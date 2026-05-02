"""
Filesystem-based ArtCraft handoff utilities.

This module keeps the contract between the workbench and ArtCraft explicit:

Export path:
  data/artcraft_exports/<plan_id>/
    manifest.json
    beat-01.json
    beat-02.json
    return.template.json

Return path:
  data/artcraft_returns/<plan_id>/
    return.json
    frame_01.png
    frame_02.png
    ...
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).parent.parent
EXPORT_ROOT = ROOT / "data" / "artcraft_exports"
RETURN_ROOT = ROOT / "data" / "artcraft_returns"


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))


def export_plan(plan: dict, execution: dict, visual_variants: list[dict]) -> Path:
    plan_id = plan["plan_id"]
    out_dir = EXPORT_ROOT / plan_id
    out_dir.mkdir(parents=True, exist_ok=True)

    selected_ids = set(plan.get("selected_visual_angle_variant_ids", []))
    selected = [v for v in visual_variants if v.get("angle_variant_id") in selected_ids]

    manifest = {
        "plan_id": plan_id,
        "execution_variant_id": plan.get("execution_variant_id"),
        "concept_id": plan.get("concept_id"),
        "theme_id": plan.get("theme_id"),
        "core_theme": plan.get("core_theme"),
        "matched_product": plan.get("matched_product"),
        "artcraft_mode": plan.get("artcraft_mode"),
        "expected_return_artifact": plan.get("artcraft_return_artifact"),
        "selected_visual_angle_variant_ids": plan.get("selected_visual_angle_variant_ids", []),
        "notes": plan.get("plan_notes", ""),
        "execution": {
            "hook": execution.get("hook"),
            "story_device": execution.get("story_device"),
            "emotion_arc": execution.get("emotion_arc"),
            "world": execution.get("world"),
            "protagonist": execution.get("protagonist"),
            "anchored_sub_pain": execution.get("anchored_sub_pain"),
            "shot_prompts": execution.get("shot_prompts", []),
        },
    }
    _write_json(out_dir / "manifest.json", manifest)

    beats = {}
    for v in selected:
        beat = v.get("source_shot_window") or "concept-level"
        beats.setdefault(beat, []).append(v)

    for idx, (beat, rows) in enumerate(sorted(beats.items()), start=1):
        beat_payload = {
            "plan_id": plan_id,
            "execution_variant_id": plan.get("execution_variant_id"),
            "beat": beat,
            "variants": rows,
        }
        _write_json(out_dir / f"beat-{idx:02d}.json", beat_payload)

    return_template = {
        "plan_id": plan_id,
        "execution_variant_id": plan.get("execution_variant_id"),
        "artifact_type": plan.get("artcraft_return_artifact", "storyboard frames"),
        "selected_angle_variant_ids": plan.get("selected_visual_angle_variant_ids", []),
        "frames": [
            "/absolute/path/to/frame_01.png"
        ],
        "artifacts": [
            {
                "angle_variant_id": plan.get("selected_visual_angle_variant_ids", [""])[0] if plan.get("selected_visual_angle_variant_ids") else "",
                "source_shot_window": "",
                "frame_path": "/absolute/path/to/frame_01.png",
                "scene_json_path": "",
                "camera_setup_notes": "",
                "operator_notes": "",
            }
        ],
        "scene_json_path": "",
        "camera_setup_notes": "",
        "operator_notes": "",
    }
    _write_json(out_dir / "return.template.json", return_template)
    return out_dir


def load_return(plan_id: str) -> dict | None:
    path = RETURN_ROOT / plan_id / "return.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def import_return(plan_id: str) -> tuple[dict | None, Path]:
    path = RETURN_ROOT / plan_id / "return.json"
    if not path.exists():
        return None, path
    try:
        return json.loads(path.read_text()), path
    except Exception:
        return None, path
