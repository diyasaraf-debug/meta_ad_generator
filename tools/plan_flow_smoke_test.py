"""
Create a sample approved plan, export it to ArtCraft, and optionally simulate
an ArtCraft return so the approved-plan flow can be exercised end to end.

Usage:
  python3 tools/plan_flow_smoke_test.py
  python3 tools/plan_flow_smoke_test.py --execution-id ang-...
"""

from __future__ import annotations

import argparse
import json
import time
import uuid
from collections import defaultdict
from pathlib import Path

from artcraft_handoff import EXPORT_ROOT, RETURN_ROOT, export_plan

ROOT = Path(__file__).parent.parent
EXECUTIONS_PATH = ROOT / "data" / "execution_variants.json"
LEGACY_EXECUTIONS_PATH = ROOT / "data" / "angles.json"
VISUAL_ANGLES_PATH = ROOT / "data" / "visual_angle_variants.json"
APPROVED_PLANS_PATH = ROOT / "data" / "approved_generation_plans.jsonl"
PORTRAIT_FALLBACK = ROOT / "data" / "protagonist_portraits" / "aanya-28-mumbai.png"


def load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text())


def load_execution_variants() -> list[dict]:
    if EXECUTIONS_PATH.exists():
        return load_json(EXECUTIONS_PATH, [])
    if LEGACY_EXECUTIONS_PATH.exists():
        return load_json(LEGACY_EXECUTIONS_PATH, [])
    raise SystemExit("No execution variants found. Run Layer 3 first.")


def load_visual_angle_variants() -> list[dict]:
    if not VISUAL_ANGLES_PATH.exists():
        raise SystemExit("No visual_angle_variants.json found. Run visual_angle_exploration.py first.")
    return load_json(VISUAL_ANGLES_PATH, [])


def append_jsonl(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {**record, "ts": time.time()}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def select_first_variant_per_beat(execution_id: str, visuals: list[dict]) -> list[str]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in visuals:
        if row.get("execution_variant_id") == execution_id:
            grouped[row.get("source_shot_window") or "concept-level"].append(row)
    selected = []
    for beat in sorted(grouped):
        selected.append(grouped[beat][0]["angle_variant_id"])
    return selected


def build_plan(execution: dict, selected_visual_ids: list[str]) -> dict:
    plan_id = f"plan-smoke-{uuid.uuid4().hex[:8]}"
    return {
        "plan_id": plan_id,
        "status": "approved_for_generation",
        "reviewer_id": "smoke-test@local",
        "concept_id": execution.get("concept_id"),
        "execution_variant_id": execution.get("angle_id"),
        "theme_id": execution.get("theme_id"),
        "core_theme": execution.get("core_theme"),
        "matched_product": execution.get("matched_product"),
        "reference_execution_variant_ids": execution.get("reference_execution_variant_ids", []),
        "selected_visual_angle_variant_ids": selected_visual_ids,
        "selected_visual_angle_variants_by_beat": {},
        "artcraft_mode": "storyboard frames return",
        "artcraft_return_artifact": "storyboard frames",
        "artcraft_artifact_path": "",
        "artcraft_export_dir": str((EXPORT_ROOT / plan_id).resolve()),
        "artcraft_return_dir": str((RETURN_ROOT / plan_id).resolve()),
        "plan_notes": "Auto-generated smoke test plan.",
    }


def simulate_return(plan: dict) -> Path:
    return_dir = RETURN_ROOT / plan["plan_id"]
    return_dir.mkdir(parents=True, exist_ok=True)
    frame = PORTRAIT_FALLBACK.resolve() if PORTRAIT_FALLBACK.exists() else ""
    payload = {
        "plan_id": plan["plan_id"],
        "execution_variant_id": plan["execution_variant_id"],
        "artifact_type": "storyboard frames",
        "selected_angle_variant_ids": plan["selected_visual_angle_variant_ids"],
        "frames": [str(frame)] if frame else [],
        "scene_json_path": "",
        "camera_setup_notes": "Favor the selected viewpoint framing and keep product readable in frame.",
        "operator_notes": "Smoke-test ArtCraft return payload.",
    }
    path = return_dir / "return.json"
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--execution-id", help="specific execution angle_id to use")
    ap.add_argument("--no-return", action="store_true", help="do not create a simulated ArtCraft return")
    args = ap.parse_args()

    executions = load_execution_variants()
    visuals = load_visual_angle_variants()

    if args.execution_id:
        matches = [e for e in executions if e.get("angle_id") == args.execution_id]
        if not matches:
            raise SystemExit(f"execution_id {args.execution_id} not found")
        execution = matches[0]
    else:
        execution = executions[0]

    selected_visual_ids = select_first_variant_per_beat(execution["angle_id"], visuals)
    if not selected_visual_ids:
        raise SystemExit(f"No visual angle variants found for execution {execution['angle_id']}")

    plan = build_plan(execution, selected_visual_ids)
    append_jsonl(APPROVED_PLANS_PATH, plan)
    export_dir = export_plan(plan, execution, visuals)
    print(f"Created approved plan: {plan['plan_id']}")
    print(f"Exported ArtCraft package -> {export_dir}")

    if not args.no_return:
        return_path = simulate_return(plan)
        print(f"Simulated ArtCraft return -> {return_path}")

    print("\nNext step:")
    print(f"python3 5_production/build_ad.py --plan-id {plan['plan_id']} --dry-run")


if __name__ == "__main__":
    main()
