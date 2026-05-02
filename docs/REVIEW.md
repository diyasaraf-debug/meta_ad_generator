# Human Review Workflow / Workbench

The pipeline has three explicit human gates. Each has a role, an SLA, an
interface, and an escalation rule.

```
Layer 1 output → INSIGHT VALIDATION → Layer 3 → EXECUTION APPROVAL → Layer 4 → FINAL VIDEO APPROVAL → ship
```

All three gates use the same Streamlit workbench: `tools/review_app.py`.

---

## Roles

| Role | Owns | What they look for |
|---|---|---|
| **Insight Validator** | Approves / rejects each `theme_id` in `data/insights.json` | Is the pain real? Is the user voice authentic Indian-layman? Are the matched products plausible? Is the cluster size big enough to act on? |
| **Execution Approver** | Approves / rejects each `angle_id` in `data/execution_variants.json` | Is the hook scroll-stopping? Does the execution feel buildable in 15s? Do the `shot_prompts`, `voiceover_script`, and `text_overlays` stay faithful to the concept and user pain? Is the matched_product sensible? |
| **Final Video Approver** | Approves / rejects each generated mp4 + its TRIBE profile | Does the final ad execute the angle faithfully? Are TRIBE diagnostic flags acceptable (no high-arousal / low-valence offense risk, no glaring fluency drops)? Brand-safe? |

Same person can hold multiple roles in early stages — but every decision is logged with the role they used.

---

## SLA

Each gate has a 24-hour clock from item-ready → decision.

| Gate | SLA | Escalation if missed |
|---|---|---|
| Insight validation | 24h after Layer 1 produces `data/insights.json` | Auto-escalate to backup reviewer (Slack / email) |
| Execution approval | 24h after Layer 3 produces `data/execution_variants.json` for an approved theme | Auto-escalate; execution skipped to next theme if still no review at 48h |
| Final video approval | 24h after Layer 4 produces the mp4 | Auto-escalate; never auto-ship |

These SLAs are enforced by a scheduled agent (see "Stale-review escalation" below). Until that's wired, treat them as targets.

---

## Interface

**Streamlit workbench** at `tools/review_app.py`.

Run:
```bash
cd "/Users/diyasaraf/Documents/Claude/Projects/Meta ad generation"
venv/bin/pip install streamlit  # one-time
venv/bin/streamlit run tools/review_app.py
```

The workbench now includes:
- Insights explorer
- Competitor library
- Execution library
- Execution review
- Generation readiness
- Visual-angle / ArtCraft workbench
- Approved generation plans
- Final video review

### Competitor counting rules

For benchmark and category-summary purposes, the workbench should interpret
competitor media using these rules:

- **Canonical competitor ad**: the base `library_id` creative that counts once
  toward competitor coverage and benchmark curves.
- **Duplicate creative family**: multiple `library_id`s that point to the same
  or near-identical underlying creative. These should be collapsed or treated
  as one family for aggregation.
- **Ablation / diagnostic variant**: files like `_full`, `_blurred`,
  `_no_audio`, `_no_video`, `_no_voice`. These are research variants for the
  same base ad and must not be counted as additional competitor ads.

Practical rule for the current UI:
- show and benchmark **base competitor creatives only**
- do not inflate competitor counts using ablation files
- avoid overweighting obvious duplicate creative families in category summaries

Each reviewable item shows:
- The full record (sub-pains for themes; hook + shot prompts + voiceover/text overlays for executions; mp4 + TRIBE profile for videos)
- Approve / Reject buttons + a comment field
- A note if the item has already been reviewed (you can override but the prior decision is preserved)

All decisions append to `data/review_log.jsonl` — never overwritten, never deleted.

Approved execution + visual-angle selections append to `data/approved_generation_plans.jsonl`.

### Generation readiness semantics

An execution is marked **ready** in the workbench only when all of the following are true:
- it has `shot_prompts`
- it has generated visual-angle variants
- it has an approved generation plan
- the approved plan has selected visual-angle variants
- an ArtCraft return exists for that plan
- the ArtCraft return has at least one usable artifact (`frames`, `scene_json_path`, or `camera_setup_notes`)

Otherwise it is shown as **blocked** with the missing dependency listed explicitly.

## ArtCraft handoff

The workbench now supports a filesystem-based ArtCraft loop.

Export location:
`data/artcraft_exports/<plan_id>/`

Files written there:
- `manifest.json` — overall plan + execution context
- `beat-01.json`, `beat-02.json`, ... — selected visual-angle variants grouped by beat
- `return.template.json` — template for the expected ArtCraft return payload

Return location:
`data/artcraft_returns/<plan_id>/`

Expected files there:
- `return.json`
- optional frame/image artifacts referenced by `return.json`

Minimal `return.json` shape:
```json
{
  "plan_id": "plan-abc123",
  "execution_variant_id": "ang-con-sunscreen-primer-mirror-monologue",
  "artifact_type": "storyboard frames",
  "selected_angle_variant_ids": ["vangle-ang-con-...-front-closeup-beat-1"],
  "frames": ["/absolute/path/to/frame_01.png"],
  "scene_json_path": "",
  "camera_setup_notes": "",
  "operator_notes": ""
}
```

The workbench can import this payload and preview any returned storyboard frames.

---

## Audit log schema

`data/review_log.jsonl`, one JSON object per line:
```json
{
  "ts": 1761729600.123,
  "kind": "insight" | "angle" | "video",
  "item_id": "th-001" | "ang-acne-stubborn-bumps" | "ang-acne-stubborn-bumps" (video stem),
  "decision": "approve" | "reject",
  "reviewer_id": "shilpa@mamaearth.in",
  "role": "insight_validator" | "execution_approver" | "final_video_approver",
  "comment": "free text"
}
```

To replay decisions or compute reviewer-level stats: `venv/bin/python3 common/metrics.py` reads the pipeline log; reviewer stats can be a future addition.

## Approved generation plan schema

`data/approved_generation_plans.jsonl`, one JSON object per line:
```json
{
  "ts": 1761729600.123,
  "plan_id": "plan-abc123",
  "status": "approved_for_generation",
  "reviewer_id": "shilpa@mamaearth.in",
  "concept_id": "con-sunscreen-primer",
  "execution_variant_id": "ang-con-sunscreen-primer-mirror-monologue",
  "selected_visual_angle_variant_ids": ["vangle-ang-con-...-front-closeup-beat-1"],
  "selected_visual_angle_variants_by_beat": {
    "0-3s": ["vangle-..."],
    "3-7s": ["vangle-..."]
  },
  "artcraft_mode": "storyboard frames return",
  "artcraft_return_artifact": "storyboard frames",
  "artcraft_artifact_path": "/abs/path/to/storyboards",
  "plan_notes": "free text"
}
```

---

## Stale-review escalation (planned)

A scheduled agent runs every 6 hours, scans `data/insights.json`, `data/execution_variants.json`, and `data/test_clips/*.mp4` for items without a recent review_log entry, and sends a Slack ping to the role owner. After 48h with no decision, the agent auto-escalates to the backup reviewer.

**Not yet wired up.** When wiring:
1. Use `/schedule` to create a recurring remote agent
2. Connect Slack MCP for notifications
3. Configure backup reviewer addresses in `tools/escalation_config.json`

For now, escalation is manual — set a reminder somewhere external.

---

## Where this fits in observability

Every reviewable item already carries a `trace_id` from the layer that produced it (Layer 1, Layer 3, Layer 3.5). When a reviewer rejects an item, the comment + the original trace_id let you walk back: `common/metrics.py --trace <trace_id>` shows the entire pipeline history that produced that item.

This closes the loop on "why did this execution score low?" — rejection comment + pipeline metrics together.
