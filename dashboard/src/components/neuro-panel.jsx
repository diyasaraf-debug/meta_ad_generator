import React from 'react';
import { TRIBE } from '../lib/data.js';

// All 7 TRIBE dimensions in display order. The first 4 also exist as per-second
// timeline metrics (the graph); the last 3 are scalar-only (no timeline because
// the underlying TRIBE proxy is a network-level diagnostic, not a per-vertex
// time series). Both kinds normalize to a 0–100 score with 50 as baseline.
const DIMS = [
  { id: 'attention',  tribeKey: 'attention_capture',   label: 'Attention',         flagKey: 'attention_capture',   blurb: 'Did they look? Did the scroll break in the first 2s?' },
  { id: 'emotion',    tribeKey: 'emotional_response',  label: 'Emotional response', flagKey: 'emotional_response',  blurb: 'Did they feel something — arousal, valence, gut reaction?' },
  { id: 'memory',     tribeKey: 'memory_encoding',     label: 'Memory',            flagKey: 'memory_encoding',     blurb: 'Will they remember the brand / product after the scroll?' },
  { id: 'intent',     tribeKey: 'behavioral_intent',   label: 'Buying intent',     flagKey: 'behavioral_intent',   blurb: 'Did it move them toward action — search, save, purchase?' },
  { id: 'clarity',    tribeKey: 'cognitive_fluency',   label: 'Clarity',           flagKey: 'cognitive_fluency',   blurb: 'Was the ad easy to follow, or did the brain have to work too hard?', kind: 'scalar' },
  { id: 'resonance',  tribeKey: 'contextual_fit',      label: 'Resonance',         flagKey: 'contextual_fit',      blurb: 'Did it fit this audience (India) and platform (Reels)?', kind: 'scalar' },
  { id: 'gut',        tribeKey: 'pre_reflexive',       label: 'Gut reaction',      flagKey: 'pre_reflexive',       blurb: 'First-second instant impression — pre-thought, pre-judgment.', kind: 'scalar' },
];

// Map a raw TRIBE composite (z-score, typically –1 to +5) to a 0–100 score with
// 50 = baseline. Linear in the ±2σ band: z=+2 → 100, z=0 → 50, z=–2 → 0.
// This is the same "directional only" normalization used for the per-second
// timelines. Honest, not calibrated to outcomes.
function zToScore(z) {
  if (z == null || Number.isNaN(z)) return null;
  return Math.max(0, Math.min(100, Math.round(50 + 25 * z)));
}

// Pull a composite for a dimension. Some dimensions (emotional_response,
// pre_reflexive) don't have a single 'composite' field — we average their
// listed sub-metrics so every row gets a comparable score.
function compositeFor(profile, tribeKey) {
  const block = profile?.[tribeKey];
  if (!block || typeof block !== 'object') return null;
  if (typeof block.composite === 'number') return block.composite;
  // Fallback: mean of numeric sub-fields
  const vals = Object.values(block).filter((v) => typeof v === 'number');
  if (!vals.length) return null;
  return vals.reduce((a, b) => a + b, 0) / vals.length;
}

function colorFor(score) {
  if (score == null) return 'var(--ink-4)';
  if (score >= 65) return 'var(--pos)';
  if (score >= 50) return 'var(--m-memory)';
  if (score >= 35) return 'var(--m-intent)';
  return 'var(--neg)';
}

function Row({ dim, profile, flagFix }) {
  const z = compositeFor(profile, dim.tribeKey);
  const score = zToScore(z);
  const flagged = !!flagFix;
  return (
    <div className={'np-row' + (flagged ? ' np-row-flag' : '')}>
      <div className="np-row-l">
        <div className="np-label">
          {dim.label}
          {dim.kind === 'scalar' && <span className="np-scalar-tag">scalar</span>}
          {flagged && <span className="np-flag">⚠</span>}
        </div>
        <div className="np-blurb">{dim.blurb}</div>
        {flagged && (
          <div className="np-fix">
            <span className="t-meta-mono">FIX HINT</span> {flagFix}
          </div>
        )}
      </div>
      <div className="np-row-r">
        <div className="np-bar-track">
          <div
            className="np-bar-fill"
            style={{
              width: `${score ?? 50}%`,
              background: colorFor(score),
            }}
          />
          <div className="np-bar-baseline" />
        </div>
        <div className="np-score" style={{ color: colorFor(score) }}>
          {score == null ? '—' : score}
        </div>
        <div className="np-z">z {z == null ? '—' : (z >= 0 ? '+' : '') + z.toFixed(2)}</div>
      </div>
    </div>
  );
}

/**
 * NeuroPanel — the full 7-dimension TRIBE profile for one ad.
 *
 * Surfaces:
 *  - 4 timeline metrics + 3 scalar dimensions, all on a 0–100 scale
 *  - The raw z-score next to each so power users see the underlying signal
 *  - diagnostic_flags from profile.json as ⚠ + plain-English fix hint
 *
 * Props:
 *   profile: the full TRIBE profile object (raw z-scores) from dashboard.json
 *   title:   optional header
 */
export function NeuroPanel({ profile, title }) {
  if (!profile) {
    return (
      <div className="neuro-panel">
        <div className="t-meta-mono" style={{ marginBottom: 12 }}>
          {title || 'Neuro profile'}
        </div>
        <div className="muted" style={{ fontSize: 13 }}>
          ⚠ TRIBE not scored yet — neuro profile unavailable.
        </div>
      </div>
    );
  }

  const flagsByKey = {};
  for (const flag of profile.diagnostic_flags || []) {
    if (flag?.low) flagsByKey[flag.low] = flag.fix || 'no fix recorded';
  }

  return (
    <div className="neuro-panel">
      <div className="np-head">
        <div className="t-meta-mono">{title || 'Neuro profile · all 7 dimensions'}</div>
        <div className="t-meta-mono" style={{ color: 'var(--ink-4)' }}>
          z-scores normalised to 0–100 · 50 = baseline · directional only
        </div>
      </div>
      <div className="np-rows">
        {DIMS.map((dim) => (
          <Row
            key={dim.id}
            dim={dim}
            profile={profile}
            flagFix={flagsByKey[dim.flagKey]}
          />
        ))}
      </div>
      {profile.calibration_status && (
        <div className="np-foot">
          calibration: {profile.calibration_status}
        </div>
      )}
    </div>
  );
}
