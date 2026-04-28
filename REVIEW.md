# Human Review Workflow

The pipeline has three explicit human gates. Each has a role, an SLA, an
interface, and an escalation rule.

```
Layer 1 output → INSIGHT VALIDATION → Layer 3 → ANGLE APPROVAL → Layer 4 → FINAL VIDEO APPROVAL → ship
```

All three gates use the same Streamlit app: `review/review_app.py`.

---

## Roles

| Role | Owns | What they look for |
|---|---|---|
| **Insight Validator** | Approves / rejects each `theme_id` in `data/insights.json` | Is the pain real? Is the user voice authentic Indian-layman? Are the matched products plausible? Is the cluster size big enough to act on? |
| **Angle Approver** | Approves / rejects each `angle_id` in `data/angles.json` | Is the hook scroll-stopping? Does the visual brief match the Indian UGC aesthetic (real woman, soft warm light, cozy backdrop)? Is the format buildable in 15s? Is the matched_product sensible? |
| **Final Video Approver** | Approves / rejects each generated mp4 + its TRIBE profile | Does the final ad execute the angle faithfully? Are TRIBE diagnostic flags acceptable (no high-arousal / low-valence offense risk, no glaring fluency drops)? Brand-safe? |

Same person can hold multiple roles in early stages — but every decision is logged with the role they used.

---

## SLA

Each gate has a 24-hour clock from item-ready → decision.

| Gate | SLA | Escalation if missed |
|---|---|---|
| Insight validation | 24h after Layer 1 produces `data/insights.json` | Auto-escalate to backup reviewer (Slack / email) |
| Angle approval | 24h after Layer 3 produces `data/angles.json` for an approved theme | Auto-escalate; angle skipped to next theme if still no review at 48h |
| Final video approval | 24h after Layer 4 produces the mp4 | Auto-escalate; never auto-ship |

These SLAs are enforced by a scheduled agent (see "Stale-review escalation" below). Until that's wired, treat them as targets.

---

## Interface

**Streamlit app** at `review/review_app.py`.

Run:
```bash
cd "/Users/diyasaraf/Documents/Claude/Projects/Meta ad generation"
venv/bin/pip install streamlit  # one-time
venv/bin/streamlit run review/review_app.py
```

Three tabs (one per role). Each item shows:
- The full record (sub-pains for themes; hook + visual_brief for angles; mp4 + TRIBE profile for videos)
- Approve / Reject buttons + a comment field
- A note if the item has already been reviewed (you can override but the prior decision is preserved)

All decisions append to `data/review_log.jsonl` — never overwritten, never deleted.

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
  "role": "insight_validator" | "angle_approver" | "final_video_approver",
  "comment": "free text"
}
```

To replay decisions or compute reviewer-level stats: `venv/bin/python3 common/metrics.py` reads the pipeline log; reviewer stats can be a future addition.

---

## Stale-review escalation (planned)

A scheduled agent runs every 6 hours, scans `data/insights.json`, `data/angles.json`, and `data/test_clips/*.mp4` for items without a recent review_log entry, and sends a Slack ping to the role owner. After 48h with no decision, the agent auto-escalates to the backup reviewer.

**Not yet wired up.** When wiring:
1. Use `/schedule` to create a recurring remote agent
2. Connect Slack MCP for notifications
3. Configure backup reviewer addresses in `review/escalation_config.json`

For now, escalation is manual — set a reminder somewhere external.

---

## Where this fits in observability

Every reviewable item already carries a `trace_id` from the layer that produced it (Layer 1, Layer 3, Layer 3.5). When a reviewer rejects an item, the comment + the original trace_id let you walk back: `common/metrics.py --trace <trace_id>` shows the entire pipeline history that produced that item.

This closes the loop on "why did this angle score low?" — rejection comment + pipeline metrics together.
