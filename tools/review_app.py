"""
Streamlit workbench for the ad generation pipeline.

This is no longer just a reviewer UI. It now covers the TRIBE-independent
workflow needed before final generation:

  1. Insights explorer
  2. Competitor execution library
  3. Execution review
  4. Visual-angle / ArtCraft workbench
  5. Approved generation plan builder
  6. Final video review

Decisions are appended to data/review_log.jsonl.
Approved generation plans are appended to data/approved_generation_plans.jsonl.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import uuid
from collections import Counter, defaultdict
from pathlib import Path

import streamlit as st
from artcraft_handoff import EXPORT_ROOT, RETURN_ROOT, export_plan, import_return
from benchmark_sets import build_benchmark_sets
from category_intelligence import build_category_summaries
from graph_models import (
    METRIC_DEFS,
    build_graph_model,
    compare_models,
    list_graphable_ads,
    nearest_timeline_row,
    suggest_fix,
)
from variation_sets import build_variation_sets

try:
    import plotly.graph_objects as go
except Exception:  # pragma: no cover - UI fallback
    go = None

ROOT = Path(__file__).parent.parent
INSIGHTS_PATH = ROOT / "data" / "insights.json"
EXECUTIONS_PATH = ROOT / "data" / "execution_variants.json"
LEGACY_ANGLES_PATH = ROOT / "data" / "angles.json"
VISUAL_ANGLES_PATH = ROOT / "data" / "visual_angle_variants.json"
EXECUTION_LIBRARY_PATH = ROOT / "data" / "execution_variant_library.json"
COMPETITOR_ANALYSIS_PATH = ROOT / "data" / "competitor_creative_analysis.json"
COMPETITOR_ADS_PATH = ROOT / "data" / "competitor_ads.json"
REVIEW_LOG = ROOT / "data" / "review_log.jsonl"
APPROVED_PLANS_LOG = ROOT / "data" / "approved_generation_plans.jsonl"
GENERATED_ADS_DIR = ROOT / "data" / "generated_ads"
TRIBE_PROFILES_DIR = ROOT / "data" / "tribe_predictions"
TEST_CLIPS_DIR = ROOT / "data" / "test_clips"


def append_jsonl(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {**record, "ts": time.time()}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def load_review_log() -> list[dict]:
    return load_jsonl(REVIEW_LOG)


def load_approved_plans() -> list[dict]:
    return load_jsonl(APPROVED_PLANS_LOG)


def latest_log_record(item_id: str, kind: str) -> dict | None:
    matches = [r for r in load_review_log() if r.get("item_id") == item_id and r.get("kind") == kind]
    return matches[-1] if matches else None


def latest_plan_for_execution(execution_id: str) -> dict | None:
    matches = [r for r in load_approved_plans() if r.get("execution_variant_id") == execution_id]
    return matches[-1] if matches else None


def load_execution_variants() -> list[dict]:
    if EXECUTIONS_PATH.exists():
        return load_json(EXECUTIONS_PATH, [])
    if LEGACY_ANGLES_PATH.exists():
        return load_json(LEGACY_ANGLES_PATH, [])
    return []


def run_local_generation(cmd: list[str]) -> tuple[bool, str]:
    try:
        result = subprocess.run(
            cmd,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
    except Exception as exc:
        return False, str(exc)

    output = (result.stdout or "").strip()
    err = (result.stderr or "").strip()
    combined = "\n".join(part for part in [output, err] if part).strip()
    return result.returncode == 0, combined


def load_visual_angle_variants() -> list[dict]:
    return load_json(VISUAL_ANGLES_PATH, [])


def load_execution_library() -> list[dict]:
    return load_json(EXECUTION_LIBRARY_PATH, {}).get("variants", [])


def load_competitor_analysis() -> list[dict]:
    return load_json(COMPETITOR_ANALYSIS_PATH, [])


def load_competitor_ads() -> list[dict]:
    return load_json(COMPETITOR_ADS_PATH, [])


def related_visual_angles(execution_id: str) -> list[dict]:
    return [v for v in load_visual_angle_variants() if v.get("execution_variant_id") == execution_id]


def shot_windows_for_execution(execution: dict) -> list[str]:
    windows = []
    for shot in execution.get("shot_prompts") or []:
        windows.append(f"{shot.get('t_start', '?')}-{shot.get('t_end', '?')}s")
    return windows


def validate_plan_selection(execution: dict, selected_visual_ids: list[str], visuals: list[dict]) -> tuple[list[str], list[str], dict[str, list[str]]]:
    blockers: list[str] = []
    warnings: list[str] = []
    selected_set = set(selected_visual_ids)
    selected_rows = [v for v in visuals if v.get("angle_variant_id") in selected_set]

    if not selected_visual_ids:
        blockers.append("select at least one visual-angle variant")
        return blockers, warnings, {}

    selected_by_beat: dict[str, list[str]] = defaultdict(list)
    for row in selected_rows:
        selected_by_beat[row.get("source_shot_window") or "concept-level"].append(row.get("angle_variant_id"))

    shot_windows = shot_windows_for_execution(execution)
    if shot_windows:
        missing = [window for window in shot_windows if not selected_by_beat.get(window)]
        if missing:
            blockers.append("missing selected visual angle for beat(s): " + ", ".join(missing))
        extra = [beat for beat in selected_by_beat if beat not in shot_windows]
        if extra:
            warnings.append("selected visuals include non-shot beat keys: " + ", ".join(extra))
    elif not selected_rows:
        blockers.append("selected visual-angle ids do not map to this execution")

    unmatched_ids = [vid for vid in selected_visual_ids if vid not in {row.get("angle_variant_id") for row in selected_rows}]
    if unmatched_ids:
        blockers.append("unknown selected visual-angle ids: " + ", ".join(unmatched_ids))

    for beat, ids in sorted(selected_by_beat.items()):
        if len(ids) > 1:
            warnings.append(f"{beat} has {len(ids)} selected variants; production will prefer one unless mapped in the ArtCraft return")

    return blockers, warnings, dict(selected_by_beat)


def build_plan_record(
    reviewer_id: str,
    execution: dict,
    selected_visual_ids: list[str],
    artcraft_mode: str,
    artcraft_return_artifact: str,
    artifact_path: str,
    plan_notes: str,
) -> dict:
    plan_id = f"plan-{uuid.uuid4().hex[:10]}"
    all_visuals = related_visual_angles(execution.get("angle_id", ""))
    _, _, selected_by_beat = validate_plan_selection(execution, selected_visual_ids, all_visuals)

    return {
        "plan_id": plan_id,
        "status": "approved_for_generation",
        "reviewer_id": reviewer_id,
        "concept_id": execution.get("concept_id"),
        "execution_variant_id": execution.get("angle_id"),
        "theme_id": execution.get("theme_id"),
        "core_theme": execution.get("core_theme"),
        "matched_product": execution.get("matched_product"),
        "reference_execution_variant_ids": execution.get("reference_execution_variant_ids", []),
        "selected_visual_angle_variant_ids": selected_visual_ids,
        "selected_visual_angle_variants_by_beat": dict(selected_by_beat),
        "artcraft_mode": artcraft_mode,
        "artcraft_return_artifact": artcraft_return_artifact,
        "artcraft_artifact_path": artifact_path.strip(),
        "artcraft_export_dir": str((EXPORT_ROOT / plan_id).resolve()),
        "artcraft_return_dir": str((RETURN_ROOT / plan_id).resolve()),
        "plan_notes": plan_notes.strip(),
    }


def generated_video_paths() -> list[Path]:
    out = []
    if GENERATED_ADS_DIR.exists():
        out.extend(sorted(GENERATED_ADS_DIR.glob("*.mp4")))
    if TEST_CLIPS_DIR.exists():
        out.extend(sorted(TEST_CLIPS_DIR.glob("*.mp4")))
    dedup = {}
    for p in out:
        dedup[p.resolve()] = p
    return list(dedup.values())


def tribe_profile_for_stem(stem: str) -> dict | None:
    p = TRIBE_PROFILES_DIR / stem / "profile.json"
    if p.exists():
        return load_json(p, None)
    legacy = ROOT / "data" / f"e2e_profile_{stem}.json"
    if legacy.exists():
        return load_json(legacy, None)
    return None


def build_metadata_for_stem(stem: str) -> tuple[dict | None, Path | None]:
    for suffix in [".build.json", ".build.preview.json"]:
        path = GENERATED_ADS_DIR / f"{stem}{suffix}"
        if path.exists():
            return load_json(path, None), path
    return None, None


def build_metric_chart(model: dict, metric_key: str):
    if go is None:
        return None
    timeline = model.get("timeline", [])
    if not timeline:
        return None

    metric = METRIC_DEFS[metric_key]
    x = [row["t"] for row in timeline]
    y = [row[metric_key] for row in timeline]
    custom = [
        [
            row["what_happened"] or "No event annotation",
            row.get("creative_driver", ""),
            row.get("why_it_worked", ""),
            row.get("overlay", ""),
            row.get("voiceover", ""),
            round(row[metric_key] - 50.0, 1),
        ]
        for row in timeline
    ]

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=x,
        y=y,
        mode="lines",
        name=f"{metric['label']} · this ad",
        line={"color": metric["color"], "width": 3},
        customdata=custom,
        hovertemplate=(
            "Time: %{x:.1f}s<br>"
            f"{metric['label']}: %{{y:.1f}}%<br>"
            "Delta vs baseline: %{customdata[5]:+.1f}%<br>"
            "What happened: %{customdata[0]}<br>"
            "Creative driver: %{customdata[1]}<br>"
            "Why: %{customdata[2]}<br>"
            "Overlay: %{customdata[3]}<br>"
            "Voiceover: %{customdata[4]}<extra></extra>"
        ),
    ))
    summary = model.get("summaries", {}).get(metric_key, {})
    peak_x = [row["t"] for row in summary.get("peaks", [])]
    peak_y = [row["value"] for row in summary.get("peaks", [])]
    dip_x = [row["t"] for row in summary.get("dips", [])]
    dip_y = [row["value"] for row in summary.get("dips", [])]
    if peak_x:
        fig.add_trace(go.Scatter(
            x=peak_x,
            y=peak_y,
            mode="markers+text",
            name="peaks",
            marker={"color": metric["color"], "size": 10, "symbol": "diamond"},
            text=["Peak"] * len(peak_x),
            textposition="top center",
            hovertemplate="Peak at %{x:.1f}s<br>Score %{y:.1f}%<extra></extra>",
        ))
    if dip_x:
        fig.add_trace(go.Scatter(
            x=dip_x,
            y=dip_y,
            mode="markers+text",
            name="dips",
            marker={"color": "#ef4444", "size": 10, "symbol": "x"},
            text=["Dip"] * len(dip_x),
            textposition="bottom center",
            hovertemplate="Dip at %{x:.1f}s<br>Score %{y:.1f}%<extra></extra>",
        ))

    competitor_avg = model.get("competitor_average")
    if competitor_avg and competitor_avg.get(metric_key):
        fig.add_trace(go.Scatter(
            x=x,
            y=competitor_avg[metric_key],
            mode="lines",
            name="competitor average",
            line={"color": "#64748b", "width": 2, "dash": "dash"},
            hovertemplate="Time: %{x:.1f}s<br>Competitor avg: %{y:.1f}%<extra></extra>",
        ))

    fig.add_hline(y=50.0, line_dash="dot", line_color="#94a3b8")
    fig.update_layout(
        height=420,
        margin={"l": 20, "r": 20, "t": 30, "b": 20},
        xaxis={"title": "Time (0–15s)", "range": [0, 15]},
        yaxis={"title": "Normalized score (0–100%)", "range": [0, 100]},
        legend={"orientation": "h", "y": 1.08, "x": 0},
        hovermode="x unified",
    )
    return fig


def graph_model_for_ad(ad_id: str) -> dict | None:
    try:
        return build_graph_model(ad_id)
    except Exception:
        return None


def build_compare_chart(primary: dict, secondary: dict, metric_key: str):
    if go is None:
        return None
    primary_timeline = primary.get("timeline", [])
    secondary_timeline = secondary.get("timeline", [])
    if not primary_timeline or not secondary_timeline:
        return None
    metric = METRIC_DEFS[metric_key]
    x = [row["t"] for row in primary_timeline]
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=x,
        y=[row[metric_key] for row in primary_timeline],
        mode="lines",
        name=primary.get("label") or primary.get("ad_id"),
        line={"color": metric["color"], "width": 3},
    ))
    fig.add_trace(go.Scatter(
        x=[row["t"] for row in secondary_timeline],
        y=[row[metric_key] for row in secondary_timeline],
        mode="lines",
        name=secondary.get("label") or secondary.get("ad_id"),
        line={"color": "#64748b", "width": 2, "dash": "dash"},
    ))
    fig.add_hline(y=50.0, line_dash="dot", line_color="#94a3b8")
    fig.update_layout(
        height=420,
        margin={"l": 20, "r": 20, "t": 30, "b": 20},
        xaxis={"title": "Time (0–15s)", "range": [0, 15]},
        yaxis={"title": "Normalized score (0–100%)", "range": [0, 100]},
        legend={"orientation": "h", "y": 1.08, "x": 0},
        hovermode="x unified",
    )
    return fig


def readiness_rows() -> list[dict]:
    executions = load_execution_variants()
    visuals = load_visual_angle_variants()
    plans = load_approved_plans()

    visual_count_by_execution = Counter(
        v.get("execution_variant_id") for v in visuals if v.get("execution_variant_id")
    )
    latest_plan_by_execution = {}
    for plan in plans:
        latest_plan_by_execution[plan.get("execution_variant_id")] = plan

    rows = []
    for ex in executions:
        execution_id = ex.get("angle_id")
        shot_count = len(ex.get("shot_prompts") or [])
        visual_count = visual_count_by_execution.get(execution_id, 0)
        plan = latest_plan_by_execution.get(execution_id)
        plan_id = plan.get("plan_id") if plan else None
        imported_return = None
        if plan_id:
            imported_return, _ = import_return(plan_id)

        blockers = []
        if shot_count == 0:
            blockers.append("missing shot_prompts")
        if visual_count == 0:
            blockers.append("missing visual-angle variants")
        if not plan:
            blockers.append("missing approved plan")
        else:
            plan_blockers, _, _ = validate_plan_selection(
                ex,
                plan.get("selected_visual_angle_variant_ids", []),
                [v for v in visuals if v.get("execution_variant_id") == execution_id],
            )
            blockers.extend(plan_blockers)
            if not imported_return:
                blockers.append("missing ArtCraft return")
            elif not imported_return.get("frames") and not imported_return.get("scene_json_path") and not imported_return.get("camera_setup_notes"):
                blockers.append("ArtCraft return has no usable artifact")

        if blockers:
            readiness = "blocked"
        else:
            readiness = "ready"

        rows.append({
            "execution_variant_id": execution_id,
            "theme_id": ex.get("theme_id"),
            "core_theme": ex.get("core_theme"),
            "hook": ex.get("hook", ""),
            "shot_count": shot_count,
            "visual_angle_variant_count": visual_count,
            "plan_id": plan_id,
            "has_artcraft_return": bool(imported_return),
            "readiness": readiness,
            "blockers": blockers,
        })
    return rows


def render_profile(profile: dict) -> None:
    st.markdown("### TRIBE Neuromarketing Profile")
    cols = st.columns(5)
    for i, dim in enumerate(["attention_capture", "memory_encoding",
                             "cognitive_fluency", "behavioral_intent",
                             "contextual_fit"]):
        c = profile.get(dim, {}).get("composite", 0)
        cols[i].metric(dim.replace("_", " "), f"{c:+.3f}")
    em = profile.get("emotional_response", {})
    if em:
        st.markdown(f"**Emotional:** valence={em.get('valence', 0):.3f} · arousal={em.get('arousal', 0):.3f}")
    if profile.get("diagnostic_flags"):
        st.markdown("### Diagnostic flags")
        for flag in profile["diagnostic_flags"]:
            st.warning(f"**LOW {flag['low']}** → {flag['fix']}")
    st.caption(f"calibration: {profile.get('calibration_status','?')}")


st.set_page_config(page_title="Ad Engine Workbench", layout="wide")
st.sidebar.title("Workbench")
reviewer_id = st.sidebar.text_input("Your name / email", value="")
role = st.sidebar.selectbox(
    "Role",
    ["insight_validator", "execution_approver", "final_video_approver"],
)
st.sidebar.caption("Reviews and approved generation plans are persisted to JSONL logs in data/.")

if not reviewer_id:
    st.warning("Enter your name/email in the sidebar to begin.")
    st.stop()

tabs = st.tabs([
    "1. Insights",
    "2. Competitor Library",
    "3. Execution Library",
    "4. Execution Review",
    "5. Readiness",
    "6. Visual Angles",
    "7. Approved Plans",
    "8. Graph Lab",
    "9. Final Review",
])


with tabs[0]:
    st.header("Insights explorer")
    themes = load_json(INSIGHTS_PATH, [])
    if not themes:
        st.info("No insights.json yet. Run Layer 1 first.")
    else:
        for t in themes:
            tid = t["theme_id"]
            with st.expander(f"{tid} · {t['core_theme']} · n={t['total_units']} · freq={t['frequency_score']}"):
                prior = latest_log_record(tid, "insight")
                if prior:
                    st.info(f"Reviewed: **{prior['decision']}** by {prior['reviewer_id']} ({prior.get('comment','—')})")
                st.markdown("**Matched products:** " + ", ".join(
                    f"{p['brand']}/{p['name'][:40]} ({p['score']})" for p in t.get("matched_products", [])[:4]
                ))
                for sp in t.get("sub_pains", [])[:6]:
                    st.markdown(f"**{sp['sub_pain_id']}** · _{sp['user_voice']}_ ({sp['cluster_size']} users)")
                    for quote in sp.get("sample_quotes", [])[:2]:
                        st.caption(f"“{quote[:220]}”")
                comment = st.text_input("Insight comment", key=f"insight-comment-{tid}")
                c1, c2, _ = st.columns([1, 1, 4])
                if c1.button("Approve", key=f"insight-approve-{tid}"):
                    append_jsonl(REVIEW_LOG, {
                        "kind": "insight", "item_id": tid, "decision": "approve",
                        "reviewer_id": reviewer_id, "role": role, "comment": comment,
                    })
                    st.success("Insight approved.")
                if c2.button("Reject", key=f"insight-reject-{tid}"):
                    append_jsonl(REVIEW_LOG, {
                        "kind": "insight", "item_id": tid, "decision": "reject",
                        "reviewer_id": reviewer_id, "role": role, "comment": comment,
                    })
                    st.error("Insight rejected.")


with tabs[1]:
    st.header("Competitor library")
    analysis_rows = load_competitor_analysis()
    if not analysis_rows:
        st.info("No competitor_creative_analysis.json yet.")
    else:
        category_summaries = build_category_summaries()
        if category_summaries:
            st.markdown("### Category summary")
            category_map = {row["category"]: row for row in category_summaries}
            selected_category = st.selectbox("Category", list(category_map), key="competitor-category-summary")
            summary = category_map[selected_category]
            s1, s2, s3 = st.columns(3)
            s1.metric("Ads analyzed", summary["n_ads"])
            s2.metric("Graph-backed ads", summary["n_graph_backed_ads"])
            top_intent = next(iter(summary["intent_distribution"]), "unknown")
            s3.metric("Top intent", top_intent)

            st.markdown("**What works**")
            for item in summary.get("what_works", []):
                st.markdown(f"- {item}")
            if not summary.get("what_works"):
                st.caption("No summary yet.")

            st.markdown("**Exceptions / nuance**")
            if summary.get("exceptions"):
                for item in summary["exceptions"]:
                    st.markdown(f"- {item}")
            else:
                st.caption("No strong exceptions surfaced yet.")

            st.markdown("**Dominant patterns**")
            for label, values in summary.get("dominant_patterns", {}).items():
                if values:
                    st.caption(f"{label.replace('_', ' ')}: {', '.join(values)}")

            if summary.get("example_signals"):
                with st.expander("Example learnings", expanded=False):
                    for item in summary["example_signals"]:
                        st.markdown(f"- {item}")

            if summary.get("graph_highlights"):
                with st.expander("Graph-backed highlights", expanded=False):
                    for metric, moments in summary["graph_highlights"].items():
                        st.markdown(f"**{METRIC_DEFS[metric]['label']}**")
                        for moment in moments:
                            st.markdown(
                                f"- {moment['t']}s · {moment['delta_vs_baseline']:+.1f} vs baseline · "
                                f"{moment['creative_driver'] or 'unknown driver'}"
                            )
            st.markdown("### Example ads in this category")
            filtered_rows = [
                row for row in analysis_rows
                if row.get("creative_analysis", {}).get("category") == selected_category
                and "_error" not in row.get("creative_analysis", {})
            ][:8]
            for row in filtered_rows:
                ca = row.get("creative_analysis", {})
                with st.expander(
                    f"{row.get('library_id')} · {ca.get('intent')} · {ca.get('hook', {}).get('composition')} · {row.get('days_running')}d"
                ):
                    st.markdown(f"**Why it likely works:** {ca.get('winning_signals', 'No summary available.')}")
                    st.caption(
                        f"Structure: {ca.get('copy_structure')} | Register: {ca.get('production_register')} | "
                        f"Voice: {ca.get('voice', {}).get('tone')} | Music: {ca.get('music', {}).get('energy')}"
                    )

        counts = Counter(
            f"{r.get('creative_analysis', {}).get('category', 'other')}::{r.get('creative_analysis', {}).get('intent', 'unknown')}"
            for r in analysis_rows
            if "_error" not in r.get("creative_analysis", {})
        )
        st.markdown("**Top category × intent buckets**")
        st.json(dict(counts.most_common(12)))
        for r in analysis_rows[:40]:
            ca = r.get("creative_analysis", {})
            if "_error" in ca:
                continue
            label = f"{r.get('library_id')} · {r.get('brand')} · {ca.get('category')}::{ca.get('intent')} · {r.get('days_running')}d"
            with st.expander(label):
                st.markdown(f"**Hook:** {r.get('hook','')}")
                st.markdown(f"**Winning signal:** {ca.get('winning_signals','')}")
                st.markdown(
                    f"**Structure:** {ca.get('copy_structure')} | "
                    f"{ca.get('production_register')} | "
                    f"{ca.get('hook',{}).get('composition')}"
                )
                st.markdown(
                    f"**Voice / Music:** {ca.get('voice',{}).get('tone')} / "
                    f"{ca.get('voice',{}).get('accent')} / "
                    f"{ca.get('music',{}).get('energy')}"
                )
                if r.get("video_path"):
                    st.caption(r["video_path"])


with tabs[2]:
    st.header("Execution library")
    variants = load_execution_library()
    if not variants:
        st.info("No execution_variant_library.json yet.")
    else:
        for variant in variants:
            sig = variant.get("execution_signature", {})
            title = (
                f"{variant['execution_variant_id']} · "
                f"{variant['category']}::{variant['intent']} · "
                f"n={variant['n_reference_ads']}"
            )
            with st.expander(title):
                st.markdown(f"**Brief:** {variant.get('execution_brief','')}")
                st.markdown(
                    f"**Signature:** {sig.get('production_register')} | "
                    f"{sig.get('copy_structure')} | {sig.get('hook_composition')} | "
                    f"{sig.get('voice_tone')} | {sig.get('scene_setting')}"
                )
                st.markdown("**Timing priors:**")
                st.json(variant.get("timing_priors", {}))
                if variant.get("winning_patterns"):
                    st.markdown("**Winning patterns:**")
                    for bullet in variant["winning_patterns"][:6]:
                        st.markdown(f"- {bullet}")
                if variant.get("reference_ads"):
                    st.markdown("**Reference ads:**")
                    for ref in variant["reference_ads"]:
                        st.markdown(
                            f"- `{ref.get('library_id')}` {ref.get('brand')} ({ref.get('days_running')}d): {ref.get('hook','')}"
                        )


with tabs[3]:
    st.header("Execution review")
    executions = load_execution_variants()
    if not executions:
        st.info("No execution_variants.json yet. Run Layer 3 first.")
        if st.button("Generate execution variants", key="generate-executions-empty"):
            ok, output = run_local_generation([sys.executable, "3_creative/angle_generation.py"])
            if ok:
                st.success("Execution variants generated. Reload the app to see the new records.")
            else:
                st.error("Execution generation failed.")
            st.code(output or "(no output)", language="text")
    else:
        with st.expander("Generation actions", expanded=False):
            st.caption("Use this if you want to refresh execution variants from the current concept set.")
            if st.button("Regenerate execution variants", key="regenerate-executions"):
                ok, output = run_local_generation([sys.executable, "3_creative/angle_generation.py"])
                if ok:
                    st.success("Execution variants regenerated. Reload the app to refresh the view.")
                else:
                    st.error("Execution regeneration failed.")
                st.code(output or "(no output)", language="text")
        for ex in executions:
            eid = ex.get("angle_id", "?")
            label = ex.get("story_device") or ex.get("emotion_arc") or "execution"
            with st.expander(f"{eid} · {ex.get('core_theme','?')} · {label}"):
                prior = latest_log_record(eid, "angle")
                plan = latest_plan_for_execution(eid)
                if prior:
                    st.info(f"Reviewed: **{prior['decision']}** by {prior['reviewer_id']}")
                if plan:
                    st.success(f"Already has approved plan: {plan.get('plan_id')}")
                st.markdown(f"**Hook:** {ex.get('hook','')}")
                st.markdown(f"**Story device:** {ex.get('story_device','')}")
                st.markdown(f"**Arc:** {ex.get('emotion_arc','')}")
                st.markdown(f"**Anchored sub-pain:** {ex.get('anchored_sub_pain','')}")
                st.markdown(f"**Product:** {ex.get('matched_product','')}")
                if ex.get("reference_execution_variant_ids"):
                    st.markdown("**Competitor execution priors:** " + ", ".join(ex["reference_execution_variant_ids"]))
                shots = ex.get("shot_prompts") or []
                if shots:
                    st.markdown("**Shot prompts:**")
                    for sp in shots[:6]:
                        st.markdown(f"- [{sp.get('t_start','?')}-{sp.get('t_end','?')}s] {sp.get('shot','')}")
                comment = st.text_input("Execution comment", key=f"execution-comment-{eid}")
                c1, c2, _ = st.columns([1, 1, 4])
                if c1.button("Approve", key=f"execution-approve-{eid}"):
                    append_jsonl(REVIEW_LOG, {
                        "kind": "angle", "item_id": eid, "decision": "approve",
                        "reviewer_id": reviewer_id, "role": role, "comment": comment,
                    })
                    st.success("Execution approved.")
                if c2.button("Reject", key=f"execution-reject-{eid}"):
                    append_jsonl(REVIEW_LOG, {
                        "kind": "angle", "item_id": eid, "decision": "reject",
                        "reviewer_id": reviewer_id, "role": role, "comment": comment,
                    })
                    st.error("Execution rejected.")


with tabs[4]:
    st.header("Generation readiness")
    rows = readiness_rows()
    c1, c2 = st.columns(2)
    if c1.button("Generate execution variants", key="readiness-generate-executions"):
        ok, output = run_local_generation([sys.executable, "3_creative/angle_generation.py"])
        if ok:
            st.success("Execution variants generated. Reload the app to refresh readiness.")
        else:
            st.error("Execution generation failed.")
        st.code(output or "(no output)", language="text")
    if c2.button("Generate visual-angle variants", key="readiness-generate-visuals"):
        ok, output = run_local_generation([sys.executable, "3_creative/visual_angle_exploration.py"])
        if ok:
            st.success("Visual-angle variants generated. Reload the app to refresh readiness.")
        else:
            st.error("Visual-angle generation failed.")
        st.code(output or "(no output)", language="text")
    if not rows:
        st.info("No execution variants available yet.")
    else:
        ready = [r for r in rows if r["readiness"] == "ready"]
        blocked = [r for r in rows if r["readiness"] != "ready"]
        m1, m2, m3 = st.columns(3)
        m1.metric("Executions", len(rows))
        m2.metric("Ready", len(ready))
        m3.metric("Blocked", len(blocked))

        st.markdown("### Ready to build")
        if ready:
            for row in ready:
                with st.expander(f"{row['execution_variant_id']} · {row['core_theme']} · READY"):
                    st.markdown(f"**Hook:** {row['hook']}")
                    st.markdown(
                        f"Shots: {row['shot_count']} | Visual angles: {row['visual_angle_variant_count']} | "
                        f"Plan: {row['plan_id']} | ArtCraft return: yes"
                    )
        else:
            st.caption("No executions are fully ready yet.")

        st.markdown("### Blocked")
        if blocked:
            for row in blocked:
                with st.expander(f"{row['execution_variant_id']} · {row['core_theme']} · BLOCKED"):
                    st.markdown(f"**Hook:** {row['hook']}")
                    st.markdown(
                        f"Shots: {row['shot_count']} | Visual angles: {row['visual_angle_variant_count']} | "
                        f"Plan: {row['plan_id'] or 'none'} | ArtCraft return: {'yes' if row['has_artcraft_return'] else 'no'}"
                    )
                    st.markdown("**Blockers:**")
                    for blocker in row["blockers"]:
                        st.markdown(f"- {blocker}")
        else:
            st.caption("No blocked executions.")


with tabs[5]:
    st.header("Visual-angle / ArtCraft workbench")
    executions = load_execution_variants()
    visuals = load_visual_angle_variants()
    if not executions:
        st.info("No execution_variants.json yet.")
        if st.button("Generate execution variants", key="visuals-generate-executions-empty"):
            ok, output = run_local_generation([sys.executable, "3_creative/angle_generation.py"])
            if ok:
                st.success("Execution variants generated. Reload the app to continue.")
            else:
                st.error("Execution generation failed.")
            st.code(output or "(no output)", language="text")
    elif not visuals:
        st.info("No visual_angle_variants.json yet. Run visual_angle_exploration.py after execution generation.")
        c1, c2 = st.columns(2)
        if c1.button("Generate execution variants", key="visuals-generate-executions-missing-visuals"):
            ok, output = run_local_generation([sys.executable, "3_creative/angle_generation.py"])
            if ok:
                st.success("Execution variants regenerated. Reload the app if you want the latest execution set.")
            else:
                st.error("Execution regeneration failed.")
            st.code(output or "(no output)", language="text")
        if c2.button("Generate visual-angle variants", key="visuals-generate-visuals-empty"):
            ok, output = run_local_generation([sys.executable, "3_creative/visual_angle_exploration.py"])
            if ok:
                st.success("Visual-angle variants generated. Reload the app to continue.")
            else:
                st.error("Visual-angle generation failed.")
            st.code(output or "(no output)", language="text")
    else:
        with st.expander("Generation actions", expanded=False):
            c1, c2 = st.columns(2)
            if c1.button("Regenerate execution variants", key="visuals-regenerate-executions"):
                ok, output = run_local_generation([sys.executable, "3_creative/angle_generation.py"])
                if ok:
                    st.success("Execution variants regenerated. Reload the app to refresh downstream records.")
                else:
                    st.error("Execution regeneration failed.")
                st.code(output or "(no output)", language="text")
            if c2.button("Regenerate visual-angle variants", key="visuals-regenerate-visuals"):
                ok, output = run_local_generation([sys.executable, "3_creative/visual_angle_exploration.py"])
                if ok:
                    st.success("Visual-angle variants regenerated. Reload the app to refresh this view.")
                else:
                    st.error("Visual-angle regeneration failed.")
                st.code(output or "(no output)", language="text")
        ex_ids = [e.get("angle_id") for e in executions if e.get("angle_id")]
        selected_execution_id = st.selectbox("Execution variant", ex_ids)
        selected_execution = next((e for e in executions if e.get("angle_id") == selected_execution_id), None)
        related = [v for v in visuals if v.get("execution_variant_id") == selected_execution_id]
        st.caption("Use the ArtCraft blocking prompt below to stage the selected beat manually in ArtCraft.")
        if selected_execution:
            st.markdown(f"**Hook:** {selected_execution.get('hook','')}")
            st.markdown(f"**Story device:** {selected_execution.get('story_device','')}")
        beat_groups = defaultdict(list)
        for row in related:
            beat_groups[row.get("source_shot_window") or "concept-level"].append(row)
        for beat, rows in beat_groups.items():
            st.markdown(f"### Beat {beat}")
            for row in rows:
                with st.expander(
                    f"{row['angle_variant_id']} · {row['angle_family']} · {row['framing']} · best for {row['best_for']}"
                ):
                    st.markdown(f"**Rationale:** {row.get('rationale','')}")
                    if row.get("source_shot_prompt"):
                        st.markdown(f"**Source shot:** {row['source_shot_prompt']}")
                    st.markdown("**ArtCraft blocking prompt:**")
                    st.code(row.get("artcraft_blocking_prompt", ""), language="text")
        st.markdown("### ArtCraft return contract")
        st.markdown(
            "- Return one of: screenshot path, storyboard frame path(s), scene JSON path, or chosen camera setup notes.\n"
            "- Keep the selected `angle_variant_id` with the artifact so it can be attached to an approved plan."
        )
        st.markdown("### ArtCraft handoff folders")
        st.code(
            f"Exports: {EXPORT_ROOT}\nReturns: {RETURN_ROOT}",
            language="text",
        )


with tabs[6]:
    st.header("Approved generation plans")
    executions = load_execution_variants()
    visuals = load_visual_angle_variants()
    plans = load_approved_plans()
    if plans:
        st.markdown("### Existing plans")
        for plan in reversed(plans[-10:]):
            with st.expander(f"{plan.get('plan_id')} · {plan.get('execution_variant_id')} · {plan.get('status')}"):
                st.json(plan)
                imported, return_path = import_return(plan.get("plan_id"))
                if imported:
                    st.markdown("**Imported ArtCraft return**")
                    st.json(imported)
                    frame_paths = imported.get("frames", [])
                    if frame_paths:
                        valid = [fp for fp in frame_paths if Path(fp).exists()]
                        if valid:
                            st.image(valid, caption=[Path(fp).name for fp in valid], use_container_width=True)
                        else:
                            st.caption("No returned frame paths currently exist on disk.")
                else:
                    st.caption(f"Waiting for ArtCraft return at {return_path}")
    if not executions:
        st.info("No execution variants available yet.")
    else:
        execution_map = {e.get("angle_id"): e for e in executions if e.get("angle_id")}
        selected_execution_id = st.selectbox("Execution to approve for generation", list(execution_map))
        execution = execution_map[selected_execution_id]
        related = [v for v in visuals if v.get("execution_variant_id") == selected_execution_id]
        options = [v.get("angle_variant_id") for v in related]
        selected_visual_ids = st.multiselect(
            "Selected visual-angle variants",
            options,
            help="Pick the ArtCraft/storyboard viewpoint variants you want to carry into final generation.",
        )
        artcraft_mode = st.selectbox(
            "ArtCraft mode",
            ["blocking-prompt only", "scene-json return", "storyboard frames return", "camera-setup notes"],
        )
        artcraft_return_artifact = st.selectbox(
            "Expected artifact returned from ArtCraft",
            ["screenshots", "storyboard frames", "scene json", "camera setup notes"],
        )
        artifact_path = st.text_input(
            "Artifact path / note",
            value="",
            help="Absolute path or concise note describing what ArtCraft returned.",
        )
        plan_notes = st.text_area(
            "Plan notes",
            value="",
            help="Any notes about why this execution and these angle variants were chosen.",
        )
        plan_blockers, plan_warnings, selected_by_beat = validate_plan_selection(execution, selected_visual_ids, related)
        if execution.get("shot_prompts"):
            st.markdown("### Beat coverage")
            for beat in shot_windows_for_execution(execution):
                chosen = selected_by_beat.get(beat, [])
                if chosen:
                    st.success(f"{beat}: {', '.join(chosen)}")
                else:
                    st.warning(f"{beat}: no selected visual-angle variant yet")
        if plan_warnings:
            for warning in plan_warnings:
                st.warning(warning)
        if plan_blockers:
            for blocker in plan_blockers:
                st.error(blocker)
        if st.button("Create approved generation plan", disabled=bool(plan_blockers)):
            plan = build_plan_record(
                reviewer_id=reviewer_id,
                execution=execution,
                selected_visual_ids=selected_visual_ids,
                artcraft_mode=artcraft_mode,
                artcraft_return_artifact=artcraft_return_artifact,
                artifact_path=artifact_path,
                plan_notes=plan_notes,
            )
            append_jsonl(APPROVED_PLANS_LOG, plan)
            st.success(f"Approved plan created: {plan['plan_id']}")
            st.json(plan)
        latest_plan = latest_plan_for_execution(selected_execution_id)
        if latest_plan:
            st.markdown("### ArtCraft export / import")
            plan_visuals = [v for v in visuals if v.get("execution_variant_id") == selected_execution_id]
            c1, c2 = st.columns(2)
            if c1.button("Export latest plan to ArtCraft", key=f"export-artcraft-{selected_execution_id}"):
                export_dir = export_plan(latest_plan, execution, plan_visuals)
                st.success(f"Exported ArtCraft package to {export_dir}")
            imported, return_path = import_return(latest_plan.get("plan_id"))
            if c2.button("Refresh ArtCraft return", key=f"refresh-artcraft-{selected_execution_id}"):
                imported, return_path = import_return(latest_plan.get("plan_id"))
            st.caption(f"Expected return.json: {return_path}")
            st.caption(
                "ArtCraft operator flow: open exported manifest/beat JSON files, stage shots in ArtCraft, "
                "then save return.json plus any frame files under the matching return directory."
            )
            if imported:
                st.markdown("**Imported return payload**")
                st.json(imported)
                frame_paths = imported.get("frames", [])
                valid = [fp for fp in frame_paths if Path(fp).exists()]
                if valid:
                    st.markdown("**Returned storyboard frames**")
                    st.image(valid, caption=[Path(fp).name for fp in valid], use_container_width=True)
                else:
                    if frame_paths:
                        st.caption("Return payload has frame paths, but they do not exist on disk yet.")
            else:
                st.info("No ArtCraft return imported yet for the latest approved plan.")


with tabs[7]:
    st.header("Graph-first diagnostics")
    graphable_ads = list_graphable_ads()
    if not graphable_ads:
        st.info("No graphable TRIBE outputs found yet.")
    else:
        ad_map = {row["ad_id"]: row for row in graphable_ads}
        selected_ad_id = st.selectbox("Ad", list(ad_map), format_func=lambda x: ad_map[x]["label"])
        selected_metric = st.selectbox("Metric", list(METRIC_DEFS), format_func=lambda x: METRIC_DEFS[x]["label"])
        compare_options = ["None", "Competitor average"] + [row["ad_id"] for row in graphable_ads if row["ad_id"] != selected_ad_id]
        compare_target = st.selectbox(
            "Compare against",
            compare_options,
            format_func=lambda x: "None" if x == "None" else ("Competitor average" if x == "Competitor average" else ad_map[x]["label"]),
        )
        refresh = st.button("Refresh graph model", key=f"refresh-graph-{selected_ad_id}")
        model = build_graph_model(selected_ad_id, refresh=refresh)

        c1, c2, c3 = st.columns(3)
        c1.metric("Baseline", "50%")
        c2.metric("Ad type", "Competitor" if model.get("kind") == "competitor" else "Your ad")
        c3.metric("Confidence", model.get("confidence_label", "directional signal"))

        st.caption(
            "Graph standard: 50% is baseline. Above 50 indicates stronger modeled response relative to this ad's own normalized signal. "
            "Use this as a directional guide, not a causal guarantee."
        )
        benchmark_payload = build_benchmark_sets(refresh=False)
        benchmark_map = {row["category"]: row for row in benchmark_payload.get("benchmark_sets", [])}
        benchmark_row = benchmark_map.get(model.get("category"))
        if benchmark_row:
            b1, b2, b3 = st.columns(3)
            b1.metric("Category benchmark", benchmark_row.get("status", "unknown"))
            b2.metric("Competitor ads scored", benchmark_row.get("n_competitor_ads", 0))
            b3.metric("Our ads scored", benchmark_row.get("n_our_ads", 0))
            if benchmark_row.get("status") != "ready":
                st.caption("Benchmark set is not fully ready yet. More competitor TRIBE coverage is needed for a stable category baseline.")

        comparison_payload = None
        comparison_label = None
        compare_model = None
        if compare_target == "Competitor average":
            comparison_label = "Competitor average"
        elif compare_target != "None":
            compare_model = build_graph_model(compare_target)
            comparison_label = compare_model.get("label") or compare_target

        fig = None
        if compare_model:
            fig = build_compare_chart(model, compare_model, selected_metric)
            comparison_payload = compare_models(model, compare_model, selected_metric)
        else:
            fig = build_metric_chart(model, selected_metric)
        if fig is not None:
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("Plotly is not available in this environment.")

        if compare_target == "Competitor average":
            avg_series = model.get("competitor_average", {}).get(selected_metric)
            if avg_series:
                strongest_gap = min(
                    [
                        {
                            "t": row["t"],
                            "gap": round(row[selected_metric] - avg_series[i], 2),
                            "primary": row[selected_metric],
                            "secondary": avg_series[i],
                            "primary_event": row.get("what_happened", ""),
                        }
                        for i, row in enumerate(model.get("timeline", []))
                    ],
                    key=lambda row: row["gap"],
                )
                strongest_win = max(
                    [
                        {
                            "t": row["t"],
                            "gap": round(row[selected_metric] - avg_series[i], 2),
                            "primary": row[selected_metric],
                            "secondary": avg_series[i],
                            "primary_event": row.get("what_happened", ""),
                        }
                        for i, row in enumerate(model.get("timeline", []))
                    ],
                    key=lambda row: row["gap"],
                )
                c_gap, c_win = st.columns(2)
                c_gap.metric(
                    "Biggest gap vs competitor avg",
                    f"{strongest_gap['gap']:+.1f}",
                    f"at {strongest_gap['t']}s",
                )
                c_win.metric(
                    "Strongest outperformance",
                    f"{strongest_win['gap']:+.1f}",
                    f"at {strongest_win['t']}s",
                )
                st.caption(
                    f"Worst gap moment: {strongest_gap['primary_event'][:180] or 'No event annotation available.'}"
                )
            else:
                st.info("Competitor average is not available yet for this category.")
        elif comparison_payload:
            c_gap, c_win = st.columns(2)
            strongest_gap = comparison_payload.get("strongest_gap")
            strongest_win = comparison_payload.get("strongest_win")
            if strongest_gap:
                c_gap.metric(
                    f"Largest gap vs {comparison_label}",
                    f"{strongest_gap['gap']:+.1f}",
                    f"at {strongest_gap['t']}s",
                )
            if strongest_win:
                c_win.metric(
                    f"Strongest win vs {comparison_label}",
                    f"{strongest_win['gap']:+.1f}",
                    f"at {strongest_win['t']}s",
                )

        if model.get("kind") == "our_ad":
            st.markdown("### Diagnostic view")
            avg_series = model.get("competitor_average", {}).get(selected_metric)
            if avg_series:
                gap_rows = [
                    {
                        "t": row["t"],
                        "score": row[selected_metric],
                        "competitor_avg": round(avg_series[i], 2),
                        "gap": round(row[selected_metric] - avg_series[i], 2),
                        "what_happened": row.get("what_happened", ""),
                        "creative_driver": row.get("creative_driver", ""),
                        "suggested_fix": suggest_fix(selected_metric, row.get("creative_driver", ""), row.get("what_happened", "")),
                    }
                    for i, row in enumerate(model.get("timeline", []))
                ]
                weakest = sorted(gap_rows, key=lambda row: row["gap"])[:3]
                if weakest:
                    severities = []
                    for row in weakest:
                        severity = "high" if row["gap"] <= -12 else ("medium" if row["gap"] <= -6 else "low")
                        severities.append(severity)
                        st.markdown(
                            f"- **{row['t']}s** · your ad `{row['score']:.1f}%` vs competitor avg `{row['competitor_avg']:.1f}%` "
                            f"({row['gap']:+.1f}) · severity `{severity}`"
                        )
                        st.caption(
                            f"Likely reason: {row['creative_driver'] or 'unclear'} | "
                            f"What happened: {row['what_happened'][:160] or 'No event annotation yet.'}"
                        )
                        st.caption(f"Suggested next change: {row['suggested_fix']}")
                    st.markdown("#### Recommended revisions")
                    for row in weakest[:2]:
                        st.markdown(f"- At **{row['t']}s**: {row['suggested_fix']}")
                    with st.expander("Revision playbook", expanded=False):
                        for row in weakest:
                            severity = "high" if row["gap"] <= -12 else ("medium" if row["gap"] <= -6 else "low")
                            st.markdown(f"- **{row['t']}s** · severity `{severity}`")
                            st.caption(f"Reason: {row['creative_driver'] or 'unclear'}")
                            st.caption(f"Suggested next step: {row['suggested_fix']}")
                else:
                    st.caption("No weak moments identified yet.")
            else:
                st.caption("Competitor average diagnostics will appear once graph-backed competitor coverage exists for this category.")

            st.markdown("### Variation comparison")
            variation_sets = build_variation_sets(refresh=False)
            relevant_set = next((vs for vs in variation_sets if selected_ad_id in vs.get("member_ad_ids", [])), None)
            if relevant_set:
                st.caption(
                    f"Variation set: {relevant_set['variation_set_id']} | "
                    f"Base: {relevant_set['base_ad_id']} | Members: {len(relevant_set['member_ad_ids'])}"
                )
                our_variants = [member for member in relevant_set.get("members", []) if member["ad_id"] != selected_ad_id]
                if our_variants:
                    variant_id = st.selectbox(
                        "Compare this ad against a variation in the same experiment set",
                        [row["ad_id"] for row in our_variants],
                        format_func=lambda x: next(m["label"] for m in our_variants if m["ad_id"] == x),
                        key=f"variation-compare-{selected_ad_id}",
                    )
                    variant_model = build_graph_model(variant_id)
                    variation_cmp = compare_models(model, variant_model, selected_metric)
                    variant_fig = build_compare_chart(model, variant_model, selected_metric)
                    if variant_fig is not None:
                        st.plotly_chart(variant_fig, use_container_width=True)
                    strongest_gap = variation_cmp.get("strongest_gap")
                    strongest_win = variation_cmp.get("strongest_win")
                    v1, v2 = st.columns(2)
                    if strongest_win:
                        v1.metric("Best improvement window", f"{strongest_win['gap']:+.1f}", f"at {strongest_win['t']}s")
                    if strongest_gap:
                        v2.metric("Weakest comparison window", f"{strongest_gap['gap']:+.1f}", f"at {strongest_gap['t']}s")
                    if strongest_win:
                        st.caption(
                            f"Improvement moment: {strongest_win.get('primary_event')[:180] or 'No event annotation available.'}"
                        )
                    card1, card2, card3 = st.columns(3)
                    memory_cmp = compare_models(model, variant_model, "memory")
                    attention_cmp = compare_models(model, variant_model, "attention")
                    intent_cmp = compare_models(model, variant_model, "intent")
                    if memory_cmp.get("strongest_win"):
                        card1.metric("Best for memory", f"{memory_cmp['strongest_win']['gap']:+.1f}", f"at {memory_cmp['strongest_win']['t']}s")
                    if attention_cmp.get("strongest_win"):
                        card2.metric("Best for attention", f"{attention_cmp['strongest_win']['gap']:+.1f}", f"at {attention_cmp['strongest_win']['t']}s")
                    if intent_cmp.get("strongest_win"):
                        card3.metric("Best for intent", f"{intent_cmp['strongest_win']['gap']:+.1f}", f"at {intent_cmp['strongest_win']['t']}s")

                    st.markdown("#### Variation cards")
                    for member in our_variants:
                        with st.expander(member["label"]):
                            st.caption(f"Plan: {member.get('plan_id') or 'none'}")
                            st.caption(f"Build metadata: {member.get('build_metadata_path') or 'none'}")
                            st.caption(f"Graph model: {member.get('graph_model_path') or 'none'}")
                            if member.get("plan_id"):
                                st.caption("This variation is part of a tracked experiment plan.")
                            if member.get("selected_visual_angle_variant_ids"):
                                st.markdown("Selected visual angles:")
                                for vid in member["selected_visual_angle_variant_ids"][:6]:
                                    st.markdown(f"- {vid}")
                else:
                    st.caption("This variation set has no additional graph-backed members yet.")
            else:
                st.caption("No formal variation set exists yet for this ad. Graph-backed experiment sets appear once multiple related variants are available.")

        summary = model.get("summaries", {}).get(selected_metric, {})
        st.markdown("### Moment deep dive")
        state_key = f"deep-dive-{selected_ad_id}-{selected_metric}"
        if state_key not in st.session_state:
            st.session_state[state_key] = 4.0
        peak_buttons = summary.get("peaks", [])[:3]
        dip_buttons = summary.get("dips", [])[:3]
        bcols = st.columns(3)
        for i, peak in enumerate(peak_buttons):
            if bcols[i].button(f"Peak {peak['t']}s", key=f"peak-jump-{selected_ad_id}-{selected_metric}-{i}"):
                st.session_state[state_key] = float(peak["t"])
        dcols = st.columns(3)
        for i, dip in enumerate(dip_buttons):
            if dcols[i].button(f"Dip {dip['t']}s", key=f"dip-jump-{selected_ad_id}-{selected_metric}-{i}"):
                st.session_state[state_key] = float(dip["t"])
        deep_dive_time = st.slider("Inspect time", min_value=0.0, max_value=15.0, value=float(st.session_state[state_key]), step=0.5, key=f"deep-slider-{selected_ad_id}-{selected_metric}")
        st.session_state[state_key] = deep_dive_time
        moment = nearest_timeline_row(model.get("timeline", []), deep_dive_time)
        m1, m2, m3 = st.columns(3)
        m1.metric("Score", f"{moment.get(selected_metric, 0):.1f}%")
        m2.metric("Delta vs baseline", f"{float(moment.get(selected_metric, 50)) - 50:+.1f}%")
        if compare_target == "Competitor average":
            avg_series = model.get("competitor_average", {}).get(selected_metric)
            if avg_series and model.get("timeline"):
                idx = min(range(len(model["timeline"])), key=lambda i: abs(model["timeline"][i]["t"] - deep_dive_time))
                gap = float(moment.get(selected_metric, 0)) - float(avg_series[idx])
                m3.metric("Delta vs competitor avg", f"{gap:+.1f}%")
        elif compare_model:
            other_moment = nearest_timeline_row(compare_model.get("timeline", []), deep_dive_time)
            gap = float(moment.get(selected_metric, 0)) - float(other_moment.get(selected_metric, 0))
            m3.metric(f"Delta vs {comparison_label}", f"{gap:+.1f}%")

        st.markdown(f"**What happened:** {moment.get('what_happened') or 'No event annotation available yet.'}")
        st.markdown(f"**Why it likely moved:** {moment.get('why_it_worked') or 'Directional signal only.'}")
        st.markdown(f"**Creative driver:** {moment.get('creative_driver') or 'Unknown'}")
        st.markdown(f"**Suggested fix:** {suggest_fix(selected_metric, moment.get('creative_driver', ''), moment.get('what_happened', ''))}")
        modality = moment.get("modality_contributions", {})
        if modality:
            st.markdown(
                f"**Estimated modality mix:** visual {modality.get('visual', 0)}% · "
                f"audio {modality.get('audio', 0)}% · text {modality.get('text', 0)}%"
            )
        if moment.get("overlay"):
            st.caption(f"Overlay: {moment.get('overlay')}")
        if moment.get("voiceover"):
            st.caption(f"Voiceover: {moment.get('voiceover')}")
        if compare_model:
            other_moment = nearest_timeline_row(compare_model.get("timeline", []), deep_dive_time)
            st.markdown(f"**Comparison moment:** {other_moment.get('what_happened') or 'No event annotation available.'}")

        peaks = summary.get("peaks", [])
        dips = summary.get("dips", [])
        left, right = st.columns(2)
        with left:
            st.markdown("### Peaks summary")
            if peaks:
                for peak in peaks:
                    st.markdown(
                        f"- **{peak['t']}s** · {peak['value']}% ({peak['delta_vs_baseline']:+.1f})"
                    )
                    st.caption(
                        f"What happened: {peak['what_happened'][:160]} | "
                        f"Driver: {peak['creative_driver']}"
                    )
            else:
                st.caption("No peak summary available yet.")
        with right:
            st.markdown("### Dips summary")
            if dips:
                for dip in dips:
                    st.markdown(
                        f"- **{dip['t']}s** · {dip['value']}% ({dip['delta_vs_baseline']:+.1f})"
                    )
                    st.caption(
                        f"What happened: {dip['what_happened'][:160]} | "
                        f"Driver: {dip['creative_driver']}"
                    )
            else:
                st.caption("No dip summary available yet.")

        with st.expander("Graph model JSON", expanded=False):
            st.json(model)


with tabs[8]:
    st.header("Final video review")
    videos = generated_video_paths()
    if not videos:
        st.info("No generated ads or test clips found yet.")
    else:
        for vp in videos:
            vid = vp.stem
            with st.expander(f"{vid}"):
                prior = latest_log_record(vid, "video")
                if prior:
                    st.info(f"Reviewed: **{prior['decision']}** by {prior['reviewer_id']}")
                st.video(str(vp))
                build_meta, build_meta_path = build_metadata_for_stem(vid)
                if build_meta:
                    st.markdown("### Build lineage")
                    st.caption(str(build_meta_path))
                    st.markdown(
                        f"**Plan:** {build_meta.get('plan_id') or 'none'} | "
                        f"**Selected visual angles:** {len(build_meta.get('selected_visual_angle_variant_ids', []))}"
                    )
                    if build_meta.get("used_image_anchor"):
                        st.caption(f"Image anchor: {build_meta.get('used_image_anchor')}")
                    with st.expander("Build metadata"):
                        st.json(build_meta)
                profile = tribe_profile_for_stem(vid)
                if profile:
                    render_profile(profile)
                graph_model = graph_model_for_ad(vid)
                if graph_model:
                    st.markdown("### Benchmark view")
                    metric_for_review = st.selectbox(
                        "Benchmark metric",
                        list(METRIC_DEFS),
                        format_func=lambda x: METRIC_DEFS[x]["label"],
                        key=f"final-benchmark-metric-{vid}",
                    )
                    benchmark_fig = build_metric_chart(graph_model, metric_for_review)
                    if benchmark_fig is not None:
                        st.plotly_chart(benchmark_fig, use_container_width=True)
                    avg_series = graph_model.get("competitor_average", {}).get(metric_for_review)
                    if avg_series:
                        gap_rows = [
                            {
                                "t": row["t"],
                                "gap": round(row[metric_for_review] - avg_series[i], 2),
                                "what_happened": row.get("what_happened", ""),
                                "creative_driver": row.get("creative_driver", ""),
                            }
                            for i, row in enumerate(graph_model.get("timeline", []))
                        ]
                        weakest = min(gap_rows, key=lambda row: row["gap"])
                        strongest = max(gap_rows, key=lambda row: row["gap"])
                        f1, f2 = st.columns(2)
                        f1.metric("Biggest benchmark gap", f"{weakest['gap']:+.1f}", f"at {weakest['t']}s")
                        f2.metric("Strongest benchmark win", f"{strongest['gap']:+.1f}", f"at {strongest['t']}s")
                        st.caption(
                            f"Review focus: {weakest.get('what_happened')[:180] or 'No event annotation yet.'} | "
                            f"Driver: {weakest.get('creative_driver') or 'unknown'}"
                        )
                        recommendation = "approve" if weakest["gap"] > -6 else ("revise" if weakest["gap"] > -12 else "regenerate")
                        reason = (
                            "Only mild underperformance versus competitor benchmark."
                            if recommendation == "approve"
                            else "Some moments underperform and would benefit from revision."
                            if recommendation == "revise"
                            else "The benchmark gap is large enough that a new variation is likely the better path."
                        )
                        st.markdown("### Approval guidance")
                        st.success(f"Recommendation: **{recommendation.upper()}**")
                        st.caption(reason)
                        st.caption(
                            f"Directional only: this compares modeled response, not guaranteed business uplift."
                        )
                        with st.expander("Approval rationale", expanded=False):
                            st.markdown(f"- Weakest benchmark gap at **{weakest['t']}s**: {weakest['gap']:+.1f}")
                            st.markdown(f"- Strongest benchmark win at **{strongest['t']}s**: {strongest['gap']:+.1f}")
                            st.caption(
                                "Use this to decide whether the ad is competitive enough to approve now, or whether it should be revised/regenerated first."
                            )
                    else:
                        st.caption("Competitor benchmark overlay will appear once graph-backed competitor coverage exists for this category.")
                comment = st.text_input("Final video comment", key=f"video-comment-{vid}")
                c1, c2, _ = st.columns([1, 1, 4])
                if c1.button("Approve final", key=f"video-approve-{vid}"):
                    append_jsonl(REVIEW_LOG, {
                        "kind": "video", "item_id": vid, "decision": "approve",
                        "reviewer_id": reviewer_id, "role": role, "comment": comment,
                    })
                    st.success("Final video approved.")
                if c2.button("Reject final", key=f"video-reject-{vid}"):
                    append_jsonl(REVIEW_LOG, {
                        "kind": "video", "item_id": vid, "decision": "reject",
                        "reviewer_id": reviewer_id, "role": role, "comment": comment,
                    })
                    st.error("Final video rejected.")
