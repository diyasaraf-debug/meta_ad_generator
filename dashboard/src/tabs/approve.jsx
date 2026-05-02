import React, { useState } from 'react';
import { TRIBE, DASHBOARD } from '../lib/data.js';
import { TribeGraph, scoreColor } from '../components/graph.jsx';
import { PeaksDipsCard } from '../components/peaks-dips.jsx';
import { NeuroPanel } from '../components/neuro-panel.jsx';

export function ApproveTab({ theme }) {
  const [decision, setDecision] = useState(null);
  const [metric, setMetric] = useState('attention');
  const [pinned, setPinned] = useState(null);
  const [hover, setHover] = useState(null);

  const finalAd = TRIBE.OUR_AD_BASELINE;
  // Read full our-ad record so we can show its peaks/dips below the graph.
  const ourAdRecord = DASHBOARD.OUR_ADS?.[0];

  const overall = finalAd.composite
    ? Math.round(finalAd.composite.reduce((a, v) => a + v, 0) / finalAd.composite.length)
    : 50;
  const cmp = TRIBE.CATEGORY_AVG.composite || [];
  const catAvg = cmp.length ? Math.round(cmp.reduce((a, v) => a + v, 0) / cmp.length) : 50;
  const bestComp = TRIBE.COMPETITORS.filter((c) => c.curves)
    .sort((a, b) => b.curves.composite.reduce((s, v) => s + v, 0) - a.curves.composite.reduce((s, v) => s + v, 0))[0];
  const bestVal = bestComp
    ? Math.round(bestComp.curves.composite.reduce((a, v) => a + v, 0) / bestComp.curves.composite.length)
    : catAvg;

  // Time-window heuristic descriptions, not derived from this ad's event log.
  // Real per-second descriptions wire in once event logs exist for our ads.
  const reasoningFor = (info) => {
    if (!info) return null;
    if (info.t < 1.5) return 'Hook beat.';
    if (info.t < 4) return 'Problem statement window.';
    if (info.t < 8) return 'Proof / texture window.';
    if (info.t < 12) return 'Mechanism beat.';
    return 'CTA window.';
  };

  const info = pinned || hover;
  const reason = reasoningFor(info);
  const metricObj = TRIBE.METRICS.find((m) => m.id === metric);

  if (decision) {
    const map = {
      approve: { title: 'Approved.', body: 'Sent to media buying.', icon: '✓', color: 'var(--pos)' },
      revise: { title: 'Sent back.', body: 'Reopened in Create with notes pinned.', icon: '←', color: 'var(--m-memory)' },
      regenerate: { title: 'Regenerating.', body: 'Building 4 new variations.', icon: '↻', color: 'var(--accent)' },
    };
    const m = map[decision];
    return (
      <div className="bleed" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: 'calc(100vh - 56px)', textAlign: 'center', flexDirection: 'column' }}>
        <div style={{ width: 72, height: 72, borderRadius: 36, background: m.color, color: 'white', fontSize: 32, fontWeight: 600, display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: 24 }}>{m.icon}</div>
        <h2 className="t-display">{m.title}</h2>
        <p className="muted" style={{ fontSize: 15, marginTop: 12 }}>{m.body}</p>
        <button className="btn btn-ghost" style={{ marginTop: 28 }} onClick={() => setDecision(null)}>← Back</button>
      </div>
    );
  }

  const cohortN = TRIBE.CATEGORY_AVG_META.n;
  const hasRealCohort = TRIBE.CATEGORY_AVG_META.hasCurves && cohortN >= 1;
  // Heuristic recommendation based on a hand-picked ±5 threshold around the
  // cohort mean. Below n=4 we don't make a verdict — only flag the marketer
  // to use judgment. Once outcome data arrives, replace these thresholds
  // with a learned classifier (Step 5 / post-MVP calibration).
  const recommend = !hasRealCohort
    ? 'judgment'
    : cohortN < 4
      ? 'judgment'
      : overall >= catAvg + 5
        ? 'approve'
        : overall >= catAvg - 5
          ? 'revise'
          : 'regenerate';

  return (
    <div className="bleed-wide">
      <div className="step">
        <span className="num">04</span><span className="dot">/</span><span className="label">Approve</span>
      </div>
      <h1 className="t-display">Final review.</h1>

      <div className="card fade-in" style={{ marginTop: 40, padding: 40, display: 'grid', gridTemplateColumns: '1fr 1px 1fr', gap: 40, alignItems: 'center' }}>
        <div>
          <div className="t-meta-mono">Composite</div>
          <div className="score score-xl" style={{ color: scoreColor(overall), marginTop: 8 }}>{overall}</div>
          <div className="muted" style={{ marginTop: 12, fontSize: 14 }}>
            <span className={'delta ' + (overall - catAvg >= 0 ? 'pos' : 'neg')}>
              {(overall - catAvg >= 0 ? '+' : '') + (overall - catAvg)}
            </span> vs category &nbsp;·&nbsp;
            <span className={'delta ' + (overall - bestVal >= 0 ? 'pos' : 'neg')}>
              {(overall - bestVal >= 0 ? '+' : '') + (overall - bestVal)}
            </span> vs best
          </div>
        </div>
        <div style={{ background: 'var(--rule)', height: '70%' }} />
        <div>
          <div className="t-meta-mono" style={{ marginBottom: 10 }}>
            Heuristic recommendation {hasRealCohort ? `(cohort n=${cohortN})` : '(no cohort)'}
          </div>
          <div style={{ fontSize: 18, lineHeight: 1.4, marginBottom: 6 }}>
            <b style={{
              color: recommend === 'approve' ? 'var(--pos)'
                : recommend === 'regenerate' ? 'var(--neg)'
                : recommend === 'judgment' ? 'var(--ink-3)'
                : 'var(--m-memory)',
            }}>
              {recommend === 'judgment' ? 'Use judgment.' : recommend.charAt(0).toUpperCase() + recommend.slice(1) + '.'}
            </b>
          </div>
          <div className="muted" style={{ fontSize: 14, lineHeight: 1.55 }}>
            {recommend === 'judgment' && (hasRealCohort
              ? `Cohort is too small (n=${cohortN}) for a confident verdict. Use marketer judgment; treat the graph as directional.`
              : 'No TRIBE-scored cohort in this category yet. Compare against a real cohort once benchmarks are scored.')}
            {recommend === 'approve' && `Above the cohort mean by ${overall - catAvg} on composite. Heuristic only — TRIBE is uncalibrated.`}
            {recommend === 'revise' && 'Within ±5 of the cohort mean. Tighten weak windows in Create.'}
            {recommend === 'regenerate' && `Below the cohort mean by ${catAvg - overall}. Worth a fresh take.`}
          </div>
          <div style={{ display: 'flex', gap: 8, marginTop: 24 }}>
            <button className="btn" onClick={() => setDecision('regenerate')}>Regenerate</button>
            <button className="btn" onClick={() => setDecision('revise')}>Revise</button>
            <button className="btn btn-primary btn-lg" onClick={() => setDecision('approve')}>✓ Approve & ship</button>
          </div>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '320px 1fr', gap: 32, marginTop: 32, alignItems: 'start' }}>
        <div>
          <div className="media-placeholder" style={{ aspectRatio: '9/16', borderRadius: 14 }}>FINAL · 15s</div>
          <div className="t-meta-mono" style={{ marginTop: 10, textAlign: 'center' }}>v1 · TRIBE-scored</div>
        </div>

        <div>
          <div className="metric-pills" style={{ marginBottom: 14 }}>
            {TRIBE.GRAPH_METRICS.map((m) => (
              <button key={m.id} data-active={metric === m.id} onClick={() => { setMetric(m.id); setPinned(null); }}>
                <span className="swatch" style={{ background: m.color }} />
                {m.label}
              </button>
            ))}
          </div>
          <div style={{ position: 'relative' }}>
            <TribeGraph
              width={780} height={300}
              primary={finalAd[metric] || new Array(76).fill(50)}
              compare={{ points: TRIBE.CATEGORY_AVG[metric] || new Array(76).fill(50) }}
              compareIsReal={TRIBE.CATEGORY_AVG_META.hasCurves}
              compareLabel={
                TRIBE.CATEGORY_AVG_META.hasCurves
                  ? `cohort · n=${TRIBE.CATEGORY_AVG_META.n}${TRIBE.CATEGORY_AVG_META.n < 4 ? ' (directional)' : ''}`
                  : 'no cohort scored yet'
              }
              metric={metric}
              metricColor={metricObj.color}
              onHoverChange={setHover} onPin={setPinned} pinned={pinned}
            />
            {info && reason && (
              <div className="gtip" style={{
                left: Math.min(540, 48 + (info.idx / 75) * 720 + 14), top: 18,
                borderColor: pinned ? 'var(--accent)' : 'var(--rule)',
              }}>
                <div className="head">
                  <span className="t">{info.t.toFixed(1)}s</span>
                  <span className="v" style={{ color: metricObj.color }}>{info.vPrimary?.toFixed(0)}</span>
                </div>
                <div className="why">{reason}</div>
              </div>
            )}
          </div>
          {ourAdRecord?.summaries && (
            <PeaksDipsCard summaries={ourAdRecord.summaries} metric={metric} />
          )}
          {ourAdRecord?.profile && (
            <NeuroPanel profile={ourAdRecord.profile} />
          )}
        </div>
      </div>
    </div>
  );
}
