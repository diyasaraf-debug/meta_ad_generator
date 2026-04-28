"""
Streamlit reviewer UI for the ad generation pipeline.

Three review tabs, each backed by a JSONL audit log:

  1. Insight validation  — review themes + sub-pains, approve/reject + comment
  2. Angle approval      — per theme, accept/reject angles, comment
  3. Final video review  — view generated mp4 + TRIBE profile, approve/reject

Decisions are appended to data/review_log.jsonl with reviewer_id, decision,
trace_id, ts, comment. They never overwrite, never delete — full audit trail.

Run:
  venv/bin/pip install streamlit       # one-time
  venv/bin/streamlit run review/review_app.py

Configure reviewer roles + SLAs in REVIEW.md (project root).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).parent.parent
INSIGHTS_PATH = ROOT / "data" / "insights.json"
ANGLES_PATH = ROOT / "data" / "angles.json"
TRIBE_PROFILES_DIR = ROOT / "data" / "test_clips"
REVIEW_LOG = ROOT / "data" / "review_log.jsonl"


def append_decision(record: dict) -> None:
    REVIEW_LOG.parent.mkdir(parents=True, exist_ok=True)
    record = {**record, "ts": time.time()}
    with REVIEW_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def load_review_log() -> list[dict]:
    if not REVIEW_LOG.exists():
        return []
    out = []
    with REVIEW_LOG.open(encoding="utf-8") as f:
        for line in f:
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def already_reviewed(item_id: str, kind: str) -> dict | None:
    """Return the latest review for an item, if any."""
    log = load_review_log()
    matches = [r for r in log if r.get("item_id") == item_id and r.get("kind") == kind]
    return matches[-1] if matches else None


# ── Sidebar: reviewer identity ────────────────────────────────────────────────

st.set_page_config(page_title="Ad Engine Review", layout="wide")
st.sidebar.title("Reviewer")
reviewer_id = st.sidebar.text_input("Your name / email", value="")
role = st.sidebar.selectbox(
    "Role",
    ["insight_validator", "angle_approver", "final_video_approver"],
)
st.sidebar.caption("All decisions are logged with name + role. See REVIEW.md for SLA.")

if not reviewer_id:
    st.warning("Enter your name/email in the sidebar to begin.")
    st.stop()

tab1, tab2, tab3 = st.tabs(["1. Insight validation", "2. Angle approval", "3. Final video review"])


# ── Tab 1: Insight validation ─────────────────────────────────────────────────

with tab1:
    st.header("Insight validation")
    if not INSIGHTS_PATH.exists():
        st.info("No insights.json yet. Run Layer 1 first.")
    else:
        themes = json.loads(INSIGHTS_PATH.read_text())
        for t in themes:
            tid = t["theme_id"]
            with st.expander(f"{tid} · {t['core_theme']} · n={t['total_units']} · freq={t['frequency_score']}"):
                prior = already_reviewed(tid, "insight")
                if prior:
                    st.info(f"Already reviewed: **{prior['decision']}** by {prior['reviewer_id']} ({prior.get('comment','—')})")
                # Sub-pains list
                for sp in t["sub_pains"][:6]:
                    st.markdown(f"- _{sp['user_voice']}_ ({sp['cluster_size']} users)")
                # Top quotes for sanity check
                if t["sub_pains"]:
                    quote = t["sub_pains"][0]["sample_quotes"][0] if t["sub_pains"][0].get("sample_quotes") else ""
                    st.caption(f'Top user quote: "{quote[:200]}"')
                # Matched products
                tops = t.get("matched_products", [])[:3]
                if tops:
                    st.markdown("**Matched products:** " +
                                ", ".join(f"{p['brand']}/{p['name'][:40]} ({p['score']})" for p in tops))
                # Decision
                comment = st.text_input("Comment (optional)", key=f"c_{tid}")
                col1, col2, _ = st.columns([1, 1, 4])
                if col1.button("✅ Approve", key=f"a_{tid}"):
                    append_decision({"kind": "insight", "item_id": tid, "decision": "approve",
                                     "reviewer_id": reviewer_id, "role": role, "comment": comment})
                    st.success("Approved.")
                if col2.button("❌ Reject", key=f"r_{tid}"):
                    append_decision({"kind": "insight", "item_id": tid, "decision": "reject",
                                     "reviewer_id": reviewer_id, "role": role, "comment": comment})
                    st.error("Rejected.")


# ── Tab 2: Angle approval ─────────────────────────────────────────────────────

with tab2:
    st.header("Angle approval")
    if not ANGLES_PATH.exists():
        st.info("No angles.json yet. Run Layer 3 first.")
    else:
        angles = json.loads(ANGLES_PATH.read_text())
        for a in angles:
            aid = a.get("angle_id", "?")
            with st.expander(f"{aid} · {a.get('core_theme','?')} · {a.get('format','?')}"):
                prior = already_reviewed(aid, "angle")
                if prior:
                    st.info(f"Already reviewed: **{prior['decision']}** by {prior['reviewer_id']}")
                st.markdown(f"**Hook:** {a.get('hook','')}")
                st.markdown(f"**Visual:** {a.get('visual_brief','')}")
                st.markdown(f"**Arc:** {a.get('emotion_arc','')}")
                st.markdown(f"**Anchored sub-pain:** {a.get('anchored_sub_pain','')}")
                st.markdown(f"**Product:** {a.get('matched_product','')}")
                st.caption(a.get("rationale",""))
                comment = st.text_input("Comment", key=f"ac_{aid}")
                col1, col2, _ = st.columns([1, 1, 4])
                if col1.button("✅ Approve", key=f"aa_{aid}"):
                    append_decision({"kind": "angle", "item_id": aid, "decision": "approve",
                                     "reviewer_id": reviewer_id, "role": role, "comment": comment})
                    st.success("Approved.")
                if col2.button("❌ Reject", key=f"ar_{aid}"):
                    append_decision({"kind": "angle", "item_id": aid, "decision": "reject",
                                     "reviewer_id": reviewer_id, "role": role, "comment": comment})
                    st.error("Rejected.")


# ── Tab 3: Final video review ─────────────────────────────────────────────────

with tab3:
    st.header("Final video review")
    if not TRIBE_PROFILES_DIR.exists():
        st.info("No videos in data/test_clips/ yet.")
    else:
        videos = sorted(TRIBE_PROFILES_DIR.glob("*.mp4"))
        for vp in videos:
            vid = vp.stem
            with st.expander(f"{vid}"):
                prior = already_reviewed(vid, "video")
                if prior:
                    st.info(f"Already reviewed: **{prior['decision']}** by {prior['reviewer_id']}")
                st.video(str(vp))

                profile_path = ROOT / "data" / f"e2e_profile_{vid}.json"
                if profile_path.exists():
                    profile = json.loads(profile_path.read_text())
                    st.markdown("### TRIBE Neuromarketing Profile")
                    cols = st.columns(5)
                    for i, dim in enumerate(["attention_capture", "memory_encoding",
                                             "cognitive_fluency", "behavioral_intent",
                                             "contextual_fit"]):
                        c = profile[dim].get("composite", 0)
                        cols[i].metric(dim.replace("_", " "), f"{c:+.3f}")
                    em = profile["emotional_response"]
                    st.markdown(f"**Emotional:** valence={em['valence']:.3f} · arousal={em['arousal']:.3f}")
                    if profile.get("diagnostic_flags"):
                        st.markdown("### Diagnostic flags")
                        for f in profile["diagnostic_flags"]:
                            st.warning(f"**LOW {f['low']}** → {f['fix']}")
                    st.caption(f"calibration: {profile.get('calibration_status','?')}")

                comment = st.text_input("Comment", key=f"vc_{vid}")
                col1, col2, _ = st.columns([1, 1, 4])
                if col1.button("✅ Approve final", key=f"va_{vid}"):
                    append_decision({"kind": "video", "item_id": vid, "decision": "approve",
                                     "reviewer_id": reviewer_id, "role": role, "comment": comment})
                    st.success("Approved.")
                if col2.button("❌ Reject final", key=f"vr_{vid}"):
                    append_decision({"kind": "video", "item_id": vid, "decision": "reject",
                                     "reviewer_id": reviewer_id, "role": role, "comment": comment})
                    st.error("Rejected.")
