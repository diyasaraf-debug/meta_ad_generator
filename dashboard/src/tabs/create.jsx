import React, { useState, useMemo } from 'react';
import { TRIBE, DASHBOARD } from '../lib/data.js';
import { TribeGraph, scoreColor } from '../components/graph.jsx';
import { PeaksDipsCard } from '../components/peaks-dips.jsx';
import { NeuroPanel } from '../components/neuro-panel.jsx';

// Sub-metric maps. Each top-level TRIBE dimension breaks down into 3-5 raw
// proxies. We surface them as a small strip under the metric pills so the
// marketer can see *why* a metric is high/low without leaving the page. Source:
// 4_tribe/neuromarketing_profile.py — kept in sync manually for now.
const SUB_METRICS = {
  attention: [
    ['visual_spike', 'Visual orienting'],
    ['salience_engagement', 'Salience engagement'],
    ['auditory_onset', 'Auditory onset'],
  ],
  emotion: [
    ['arousal', 'Arousal'],
    ['valence', 'Valence'],
    ['visceral', 'Visceral'],
    ['reward_anticipation', 'Reward anticipation'],
    ['threat_response', 'Threat response'],
  ],
  memory: [
    ['hippocampal_engagement', 'Hippocampal engagement'],
    ['mtl_fpn_coupling', 'MTL × FPN coupling'],
    ['narrative_stability', 'Narrative stability'],
  ],
  intent: [
    ['late_desire', 'Late desire'],
    ['motor_preparation', 'Motor preparation'],
    ['decision_coherence', 'Decision coherence'],
  ],
  composite: [],
};

// TRIBE dimension key in profile.json for each metric pill id.
const TRIBE_KEY = {
  attention: 'attention_capture',
  emotion: 'emotional_response',
  memory: 'memory_encoding',
  intent: 'behavioral_intent',
};

function fmt(v) {
  if (v == null || Number.isNaN(v)) return '—';
  return (v >= 0 ? '+' : '') + Number(v).toFixed(2);
}

function pickOurAd(theme) {
  const ours = DASHBOARD.OUR_ADS || [];
  if (!ours.length) return null;
  if (!theme) return ours[0];
  // Prefer a TRIBE-scored our_ad in the same product type / category as the
  // active theme. Fall back to the first available.
  const themeCat = (theme.category || '').toLowerCase();
  const match = ours.find((a) => {
    const ac = (a.category || '').toLowerCase();
    if (themeCat === 'skincare') return ac.startsWith('skincare') || ac === 'sunscreen';
    if (themeCat === 'haircare') return ac.startsWith('haircare');
    if (themeCat === 'bodycare') return ac === 'bodycare';
    return false;
  });
  return match || ours[0];
}

function SendPlanModal({ plan, onClose }) {
  const [copied, setCopied] = useState(false);
  const json = JSON.stringify(plan, null, 2);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(json);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      /* ignore */
    }
  };
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal modal-wide" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div>
            <div className="t-meta-mono">Send to Approve</div>
            <h3 className="t-section" style={{ fontSize: 18, marginTop: 4 }}>Plan ready to commit</h3>
          </div>
          <button className="btn btn-ghost" onClick={onClose}>✕</button>
        </div>
        <div className="modal-body">
          <p className="muted" style={{ fontSize: 13, lineHeight: 1.55, marginTop: 0 }}>
            The plan below is what Approve consumes. Until the decision-log
            backend lands (Phase 8), copy this JSON and append to{' '}
            <code style={{ fontFamily: 'var(--font-mono)', fontSize: 12, padding: '1px 5px', background: 'var(--bg-inset)', borderRadius: 4 }}>
              data/approved_generation_plans.jsonl
            </code>
            {' '}as a single line.
          </p>
          <pre style={{
            background: 'var(--bg-inset)', border: '1px solid var(--rule)',
            borderRadius: 8, padding: 14, fontFamily: 'var(--font-mono)',
            fontSize: 11, lineHeight: 1.5, overflow: 'auto', maxHeight: 360,
            margin: '12px 0',
          }}>{json}</pre>
          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
            <button className="btn" onClick={onClose}>Close</button>
            <button className="btn btn-primary" onClick={copy}>
              {copied ? '✓ Copied' : 'Copy plan JSON'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

export function CreateTab({ theme }) {
  const ourAdRecord = useMemo(() => pickOurAd(theme), [theme]);
  const ourCurves = ourAdRecord?.curves || TRIBE.OUR_AD_BASELINE;
  const timeline = ourAdRecord?.timeline || [];

  const [adFields, setAdFields] = useState({
    hook: 'By 11am my skin looks ashy. Even after moisturizer.',
    problem: 'Most creams sit on top. They don’t hold past lunch.',
    message: '72-hour barrier hydration that layers under sunscreen.',
    solution: 'Polyglutamic + ceramide cream for AC + humidity skin.',
    cta: 'Try the 7-day kit.',
  });
  const [metric, setMetric] = useState('attention');
  const [pinned, setPinned] = useState(null);
  const [hover, setHover] = useState(null);
  const [showBuilder, setShowBuilder] = useState(false);
  const [showSend, setShowSend] = useState(false);

  const metricObj = TRIBE.METRICS.find((m) => m.id === metric);

  const composite = ourCurves.composite
    ? Math.round(ourCurves.composite.reduce((a, v) => a + v, 0) / ourCurves.composite.length)
    : 50;

  // Cohort delta for the verdict label
  const cohortAvg = TRIBE.CATEGORY_AVG.composite || [];
  const cohortMean = cohortAvg.length
    ? Math.round(cohortAvg.reduce((a, v) => a + v, 0) / cohortAvg.length)
    : 50;
  const cohortN = TRIBE.CATEGORY_AVG_META.n;
  const hasCohort = TRIBE.CATEGORY_AVG_META.hasCurves;
  const verdict = !hasCohort || cohortN < 4
    ? 'judgment'
    : composite >= cohortMean + 5
      ? 'on track'
      : composite >= cohortMean - 5
        ? 'tighten'
        : 'rework';

  const diffs = useMemo(() => {
    const series = ourCurves[metric] || [];
    const compare = TRIBE.CATEGORY_AVG[metric] || new Array(series.length).fill(50);
    const d = series.map((v, i) => v - compare[i]);
    let weakIdx = 0, strongIdx = 0;
    d.forEach((x, i) => {
      if (x < d[weakIdx]) weakIdx = i;
      if (x > d[strongIdx]) strongIdx = i;
    });
    return { weakIdx, strongIdx, weak: d[weakIdx], strong: d[strongIdx] };
  }, [ourCurves, metric]);

  // Find the closest peak/dip to the hovered timestamp; if it's within ~1s
  // and has Gemini-Vision content, prefer that. Otherwise use the per-second
  // event-log row. Last resort: time-window heuristic.
  const findVisionNear = (info) => {
    if (!info || !ourAdRecord?.summaries) return null;
    const summary = ourAdRecord.summaries[metric];
    if (!summary) return null;
    const candidates = [
      ...(summary.peaks || []).map((r) => ({ ...r, kind: 'peak' })),
      ...(summary.dips || []).map((r) => ({ ...r, kind: 'dip' })),
    ];
    let best = null, bestDist = 1.1;
    for (const c of candidates) {
      const dist = Math.abs(c.t - info.t);
      if (dist < bestDist && c.vision) {
        best = c; bestDist = dist;
      }
    }
    return best;
  };

  const reasoningFor = (info) => {
    if (!info) return null;
    const nearby = findVisionNear(info);
    if (nearby?.vision) {
      return {
        what: nearby.vision.what_actually_happened,
        why: nearby.vision.why_likely,
        cohort: nearby.vision.cohort_note,
        modality: nearby.modality_contributions,
        source: 'vision',
      };
    }
    const row = timeline[info.idx];
    if (row && (row.what_happened || row.creative_driver)) {
      return {
        what: row.what_happened || row.creative_driver,
        modality: row.modality_contributions,
        hint: row.suggested_fix || row.why_it_worked || null,
        source: 'event-log',
      };
    }
    const t = info.t;
    const heuristic = t < 1.5 ? 'Hook beat'
      : t < 4 ? 'Problem statement window'
      : t < 8 ? 'Proof / texture window'
      : t < 12 ? 'Mechanism beat'
      : 'CTA window';
    return { what: heuristic, modality: null, hint: null, source: 'time-window' };
  };

  const info = pinned || hover;
  const reason = reasoningFor(info);

  const subMetrics = SUB_METRICS[metric] || [];
  const profile = ourAdRecord?.profile;
  const tribeBlock = profile && metric in TRIBE_KEY ? profile[TRIBE_KEY[metric]] : null;

  const buildPlan = () => ({
    plan_id: `plan-${Date.now().toString(36)}`,
    status: 'awaiting_approval',
    created_at: new Date().toISOString(),
    theme_id: theme?.id,
    theme_core: theme?.core,
    product_type: theme?.productType,
    our_ad_id: ourAdRecord?.id,
    composite_score: composite,
    cohort: hasCohort ? { n: cohortN, mean: cohortMean, members: TRIBE.CATEGORY_AVG_META.memberIds } : null,
    verdict,
    copy: { ...adFields },
    notes: 'Generated from Create tab — see dashboard build manifest for shot-level details.',
  });

  return (
    <div className="bleed-wide">
      <div className="step">
        <span className="num">03</span><span className="dot">/</span><span className="label">Create</span>
        {theme && <span style={{ marginLeft: 14 }} className="t-meta">for “{theme.core}”</span>}
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', gap: 16 }}>
        <h1 className="t-display">Studio.</h1>
        <div style={{ display: 'flex', gap: 8 }}>
          <button className="btn" onClick={() => setShowBuilder((s) => !s)}>
            {showBuilder ? 'Hide' : 'Edit'} copy
          </button>
          <button
            className="btn btn-primary"
            onClick={() => setShowSend(true)}
            disabled={!ourAdRecord}
            title={!ourAdRecord ? 'No TRIBE-scored our-ad available' : ''}
          >
            Send to Approve →
          </button>
        </div>
      </div>

      <p className="muted" style={{ marginTop: 10, maxWidth: 720 }}>
        Pre-flight before Veo. Iterate copy + shot angles, see the predicted
        neuro profile vs the cohort, send to Approve when it clears.
      </p>

      {/* Score strip — compact verdict hero */}
      <div className="card fade-in" style={{ marginTop: 32, padding: 28 }}>
        <div style={{ display: 'grid', gridTemplateColumns: '160px 1px 1fr', gap: 28, alignItems: 'center' }}>
          <div>
            <div className="t-meta-mono">Composite · live</div>
            <div className="score score-l" style={{ color: scoreColor(composite), marginTop: 6 }}>{composite}</div>
            <div className="muted" style={{ fontSize: 12.5, marginTop: 4 }}>
              {hasCohort
                ? <>vs cohort <b style={{ color: composite - cohortMean >= 0 ? 'var(--pos)' : 'var(--neg)' }}>{(composite - cohortMean >= 0 ? '+' : '') + (composite - cohortMean)}</b> · n={cohortN}</>
                : 'vs 50 baseline (no cohort yet)'}
            </div>
          </div>
          <div style={{ background: 'var(--rule)', height: '70%', justifySelf: 'center' }} />
          <div>
            <div className="t-meta-mono">Verdict</div>
            <div style={{ marginTop: 6, fontSize: 17, lineHeight: 1.4 }}>
              {verdict === 'on track' && <b style={{ color: 'var(--pos)' }}>On track.</b>}
              {verdict === 'tighten' && <b style={{ color: 'var(--m-memory)' }}>Tighten weak windows.</b>}
              {verdict === 'rework' && <b style={{ color: 'var(--neg)' }}>Worth a rework.</b>}
              {verdict === 'judgment' && <b style={{ color: 'var(--ink-3)' }}>Use judgment.</b>}
            </div>
            <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>
              {verdict === 'judgment' && (hasCohort
                ? `Cohort too small (n=${cohortN}) for a confident verdict.`
                : 'No TRIBE-scored cohort in this category yet.')}
              {verdict === 'on track' && `Above the cohort mean by ${composite - cohortMean}. Heuristic only — TRIBE is uncalibrated.`}
              {verdict === 'tighten' && 'Within ±5 of the cohort mean. Look at the dips below.'}
              {verdict === 'rework' && `Below the cohort mean by ${cohortMean - composite}. Reconsider hook + reveal.`}
            </div>
          </div>
        </div>
      </div>

      {/* Metric pills + sub-metric strip + graph */}
      <div className="card" style={{ marginTop: 24, padding: 28 }}>
        <div className="metric-pills" style={{ marginBottom: 14 }}>
          {TRIBE.GRAPH_METRICS.map((m) => (
            <button key={m.id} data-active={metric === m.id} onClick={() => { setMetric(m.id); setPinned(null); }} title={m.blurb || ''}>
              <span className="swatch" style={{ background: m.color }} />
              {m.label}
            </button>
          ))}
        </div>

        {/* Sub-metric drill-down strip */}
        {subMetrics.length > 0 && tribeBlock && (
          <div className="submetric-strip">
            {subMetrics.map(([key, label]) => (
              <div key={key} className="submetric-cell">
                <div className="t-meta-mono">{label}</div>
                <div className="submetric-val">{fmt(tribeBlock[key])}</div>
              </div>
            ))}
          </div>
        )}

        <div style={{ position: 'relative' }}>
          <TribeGraph
            width={1100} height={340}
            primary={ourCurves[metric] || new Array(76).fill(50)}
            compare={{ points: TRIBE.CATEGORY_AVG[metric] || new Array(76).fill(50) }}
            compareIsReal={hasCohort}
            compareLabel={
              hasCohort
                ? `category avg · n=${cohortN}${cohortN < 4 ? ' (directional)' : ''}`
                : 'no cohort scored yet'
            }
            metric={metric}
            metricColor={metricObj.color}
            onHoverChange={setHover} onPin={setPinned} pinned={pinned}
            peaks={[
              { idx: diffs.weakIdx, type: 'dip', v: ourCurves[metric]?.[diffs.weakIdx] },
              { idx: diffs.strongIdx, type: 'peak', v: ourCurves[metric]?.[diffs.strongIdx] },
            ]}
          />
          {info && reason && (
            <div className="gtip" style={{
              left: Math.min(820, 48 + (info.idx / 75) * 1020 + 14), top: 24,
              borderColor: pinned ? 'var(--accent)' : 'var(--rule)',
            }}>
              <div className="head">
                <span className="t">{info.t.toFixed(1)}s</span>
                <span className="v" style={{ color: metricObj.color }}>{info.vPrimary?.toFixed(0)}</span>
              </div>
              <div className="t-meta-mono" style={{ color: 'var(--ink-3)', marginBottom: 4 }}>
                {reason.source === 'vision' ? 'Gemini Vision · directional only'
                  : reason.source === 'event-log' ? 'Co-occurring at this beat'
                  : 'Time-window heuristic'}
              </div>
              <div className="why">{reason.what}</div>
              {reason.why && (
                <div style={{ fontSize: 12.5, color: 'var(--ink-3)', marginTop: 6, lineHeight: 1.5 }}>
                  {reason.why}
                </div>
              )}
              {reason.modality && (
                <div className="pd-modality" style={{ margin: '6px 0' }}>
                  <span>visual {reason.modality.visual}%</span>
                  <span>audio {reason.modality.audio}%</span>
                  <span>text {reason.modality.text}%</span>
                </div>
              )}
              <div className="delta-row">
                <span><span className={'delta ' + (info.vPrimary >= 50 ? 'pos' : 'neg')}>
                  {(info.vPrimary - 50 >= 0 ? '+' : '') + (info.vPrimary - 50).toFixed(0)}
                </span> vs baseline</span>
                {info.vCompare != null && hasCohort && (
                  <span><span className={'delta ' + (info.vPrimary >= info.vCompare ? 'pos' : 'neg')}>
                    {(info.vPrimary - info.vCompare >= 0 ? '+' : '') + (info.vPrimary - info.vCompare).toFixed(0)}
                  </span> vs cohort</span>
                )}
              </div>
              {reason.hint && (
                <div className="pinned-hint">Pattern from cohort: {reason.hint}</div>
              )}
              {!reason.hint && (
                <div className="pinned-hint">{pinned ? 'Pinned' : 'Click to pin'} · directional</div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Widest gap callout */}
      <div className="card" style={{
        marginTop: 24, padding: 22, display: 'flex', alignItems: 'center', gap: 18,
        borderColor: 'var(--accent)', boxShadow: '0 0 0 3px var(--accent-soft)',
      }}>
        <div style={{
          width: 32, height: 32, borderRadius: 8, background: 'var(--accent)',
          color: 'white', display: 'flex', alignItems: 'center', justifyContent: 'center',
          fontWeight: 700, fontSize: 13,
        }}>!</div>
        <div style={{ flex: 1 }}>
          <div className="t-meta-mono" style={{ color: 'var(--accent-ink)' }}>
            WIDEST GAP {hasCohort ? `vs cohort (n=${cohortN})` : 'vs 50 baseline'}
          </div>
          <div style={{ fontSize: 14, marginTop: 2 }}>
            <b>{metricObj.label}</b> at {Math.round((diffs.weakIdx / 75) * 15 * 10) / 10}s is{' '}
            {diffs.weak >= 0
              ? <>ahead by <b>+{diffs.weak.toFixed(0)}</b></>
              : <>behind by <b>{diffs.weak.toFixed(0)}</b></>
            }.
          </div>
        </div>
      </div>

      {/* Peaks/dips */}
      {ourAdRecord?.summaries && (
        <PeaksDipsCard summaries={ourAdRecord.summaries} metric={metric} title="Strongest & weakest moments in your ad" />
      )}

      {/* Neuro panel — all 7 dimensions */}
      {ourAdRecord?.profile && (
        <NeuroPanel profile={ourAdRecord.profile} title="Neuro profile · all 7 dimensions for this ad" />
      )}

      {/* Angle test placeholder (Phase 3) */}
      <div className="card" style={{ marginTop: 24, padding: 22 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 6 }}>
          <div className="t-meta-mono">Angle test · Phase 3</div>
          <div className="t-meta-mono" style={{ color: 'var(--ink-4)' }}>not built yet</div>
        </div>
        <div className="muted" style={{ fontSize: 13.5, lineHeight: 1.55 }}>
          Pick 2–4 shot angles per beat from the existing{' '}
          <code style={{ fontFamily: 'var(--font-mono)', fontSize: 12, padding: '1px 5px', background: 'var(--bg-inset)', borderRadius: 4 }}>
            visual_angle_variants.json
          </code>
          , queue Veo (respects the $50/24h spend ledger), score each through TRIBE,
          overlay the curves to see which angle wins on which metric.
        </div>
      </div>

      {/* Copy editor */}
      {showBuilder && (
        <div className="card fade-in" style={{ marginTop: 24, padding: 26 }}>
          <h3 className="t-section" style={{ marginBottom: 14 }}>Copy</h3>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 }}>
            {[
              ['hook', 'Hook'], ['problem', 'Problem'],
              ['message', 'Message'], ['solution', 'Solution'],
              ['cta', 'CTA'],
            ].map(([k, l]) => (
              <div key={k} style={{ gridColumn: k === 'cta' ? 'span 2' : 'auto' }}>
                <div className="t-meta" style={{ marginBottom: 6, fontWeight: 600 }}>{l}</div>
                <textarea className="field-multiline" value={adFields[k]} onChange={(e) => setAdFields((f) => ({ ...f, [k]: e.target.value }))} />
              </div>
            ))}
          </div>
        </div>
      )}

      {showSend && <SendPlanModal plan={buildPlan()} onClose={() => setShowSend(false)} />}
    </div>
  );
}
