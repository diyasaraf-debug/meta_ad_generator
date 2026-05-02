import React, { useState } from 'react';
import { TRIBE } from '../lib/data.js';

// Each peak/dip row carries:
//   t, value, delta_vs_baseline
//   what_happened (event-log row, raw)
//   suggested_fix  (template fallback, plain English)
//   modality_contributions: {visual, audio, text}
//   vision: { what_actually_happened, why_likely, cohort_note, frame_path }
//     ← present once tools/explain_peaks_dips.py has run for this row.
//
// We prefer vision.* when present (real Gemini-Vision rephrase of the actual
// frame). Fall back to suggested_fix template otherwise.

function topRows(summary, kind, n = 2) {
  if (!summary) return [];
  const rows = summary[kind] || [];
  return rows.slice(0, n);
}

// dashboard_data.py emits frame_path relative to repo root (e.g.
// "data/peak_frames/foo.jpg"). Vite's dev server has a /repo middleware
// (configured in vite.config.js) that serves any file under the project
// root. So /repo/data/peak_frames/foo.jpg streams the actual JPG.
function frameUrl(framePath) {
  if (!framePath) return null;
  return `/repo/${framePath}`;
}

function Row({ row, kind }) {
  const [showFrame, setShowFrame] = useState(false);
  const isPeak = kind === 'peak';
  const sign = (row.delta_vs_baseline >= 0 ? '+' : '') + Math.round(row.delta_vs_baseline);
  const v = row.vision;

  const what = v?.what_actually_happened || row.what_happened || row.creative_driver || '';
  const why = v?.why_likely || '';
  const cohort = v?.cohort_note || '';
  const fallback = !v ? row.suggested_fix : null;

  return (
    <div className="pd-row">
      <div className="pd-row-head">
        <span className={'pd-tag ' + (isPeak ? 'pd-tag-peak' : 'pd-tag-dip')}>
          {isPeak ? 'PEAK' : 'DIP'}
        </span>
        <span className="pd-time">{row.t.toFixed(1)}s</span>
        <span className={'delta ' + (isPeak ? 'pos' : 'neg')}>{sign}</span>
        <span className="pd-vs">vs baseline</span>
        {v?.frame_path && (
          <button
            className="pd-frame-btn"
            onClick={() => setShowFrame((s) => !s)}
            title="Toggle the actual video frame at this moment"
          >
            {showFrame ? 'hide frame' : 'see frame'}
          </button>
        )}
      </div>

      {showFrame && v?.frame_path && (
        <div className="pd-frame">
          <img src={frameUrl(v.frame_path)} alt={`frame at ${row.t}s`} />
        </div>
      )}

      {what && (
        <div className="pd-what">
          <span className="t-meta-mono">WHAT</span> {what}
        </div>
      )}

      {row.modality_contributions && (
        <div className="pd-modality">
          <span>visual {row.modality_contributions.visual}%</span>
          <span>audio {row.modality_contributions.audio}%</span>
          <span>text {row.modality_contributions.text}%</span>
        </div>
      )}

      {why && (
        <div className="pd-why">
          <span className="t-meta-mono">WHY {isPeak ? 'IT WINS' : 'IT DROPS'}</span> {why}
        </div>
      )}

      {cohort && (
        <div className="pd-cohort">
          <span className="t-meta-mono">VS COHORT</span> {cohort}
        </div>
      )}

      {fallback && (
        <div className="pd-hint">{fallback}</div>
      )}
    </div>
  );
}

export function PeaksDipsCard({ summaries, metric, title }) {
  const summary = summaries?.[metric];
  const peaks = topRows(summary, 'peaks', 2);
  const dips = topRows(summary, 'dips', 2);
  const metricObj = TRIBE.METRICS.find((m) => m.id === metric);
  const hasVision = [...peaks, ...dips].some((r) => r.vision);

  if (!summary || (peaks.length === 0 && dips.length === 0)) {
    return null;
  }

  return (
    <div className="peaks-dips">
      <div className="pd-head">
        <div className="t-meta-mono">
          {title || 'Strongest & weakest moments'}
          {metricObj && (
            <span style={{ marginLeft: 12, color: 'var(--ink-4)' }}>
              · {metricObj.label.toLowerCase()}
            </span>
          )}
        </div>
        {hasVision && (
          <div className="t-meta-mono" style={{ color: 'var(--ink-4)' }}>
            Gemini Vision · directional only
          </div>
        )}
      </div>
      <div className="pd-grid">
        <div className="pd-col">
          <div className="pd-col-head">Strongest moments</div>
          {peaks.length === 0 && <div className="muted" style={{ fontSize: 12.5 }}>None above baseline.</div>}
          {peaks.map((row, i) => <Row key={`p${i}`} row={row} kind="peak" />)}
        </div>
        <div className="pd-col">
          <div className="pd-col-head">Weakest moments</div>
          {dips.length === 0 && <div className="muted" style={{ fontSize: 12.5 }}>None below baseline.</div>}
          {dips.map((row, i) => <Row key={`d${i}`} row={row} kind="dip" />)}
        </div>
      </div>
    </div>
  );
}
