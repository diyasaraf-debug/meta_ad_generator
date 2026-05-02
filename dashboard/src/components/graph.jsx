// TribeGraph — the standardized graph used in Analyze, Create, Approve.
// Props:
//   width, height
//   primary: array of points (length 76, values 0..100), our or focus ad
//   primaryLabel
//   compare: { label, points, dashed: true } overlay (e.g. category avg)
//   bestCompare: optional faint line
//   metric: 'composite' | 'attention' | ...
//   metricColor: css var
//   onHoverChange(info) { t, vPrimary, vCompare, idx } | null
//   onPin(info)
//   pinned: info | null
//   showAreaFill: boolean
//   peaks: [{idx, label, type:'peak'|'dip'}]  — markers
//   compact: smaller axis chrome

import React, { useRef, useState, useMemo } from 'react';

export function TribeGraph(props) {
  const {
    width = 720, height = 280,
    primary, primaryLabel = 'Our ad',
    compare = null, bestCompare = null,
    compareLabel = null,            // honest cohort label, e.g. "category avg · n=4"
    compareIsReal = true,           // false → muted dashed line + 'no cohort yet' note
    metric = 'composite',
    metricColor = 'var(--m-composite)',
    onHoverChange, onPin, pinned = null,
    showAreaFill = true,
    peaks = [],
    annotations = [],
    duration = 15,
    compact = false,
  } = props;

  const PAD_L = compact ? 38 : 48;
  const PAD_R = compact ? 18 : 24;
  const PAD_T = compact ? 18 : 24;
  const PAD_B = compact ? 28 : 38;
  const W = width, H = height;
  const innerW = W - PAD_L - PAD_R;
  const innerH = H - PAD_T - PAD_B;

  const N = primary?.length || 76;
  const dt = duration / (N - 1);
  const xAt = (i) => PAD_L + (i / (N - 1)) * innerW;
  const yAt = (v) => PAD_T + (1 - v / 100) * innerH;

  const [hoverIdx, setHoverIdx] = useState(null);
  const svgRef = useRef(null);

  const buildPath = (pts) => {
    if (!pts) return '';
    let d = `M ${xAt(0).toFixed(1)} ${yAt(pts[0]).toFixed(1)}`;
    for (let i = 1; i < pts.length; i++) {
      const x = xAt(i), y = yAt(pts[i]);
      d += ` L ${x.toFixed(1)} ${y.toFixed(1)}`;
    }
    return d;
  };
  const buildArea = (pts) => {
    if (!pts) return '';
    let d = `M ${xAt(0).toFixed(1)} ${yAt(50).toFixed(1)}`;
    for (let i = 0; i < pts.length; i++) d += ` L ${xAt(i).toFixed(1)} ${yAt(pts[i]).toFixed(1)}`;
    d += ` L ${xAt(N - 1).toFixed(1)} ${yAt(50).toFixed(1)} Z`;
    return d;
  };

  const onMove = (e) => {
    const rect = svgRef.current.getBoundingClientRect();
    const px = e.clientX - rect.left;
    const ratio = (px - PAD_L) / innerW;
    if (ratio < 0 || ratio > 1) {
      setHoverIdx(null);
      onHoverChange && onHoverChange(null);
      return;
    }
    const i = Math.round(ratio * (N - 1));
    setHoverIdx(i);
    onHoverChange && onHoverChange({
      idx: i, t: i * dt,
      vPrimary: primary[i],
      vCompare: compare ? compare.points[i] : null,
      vBest: bestCompare ? bestCompare.points[i] : null,
    });
  };
  const onLeave = () => { setHoverIdx(null); onHoverChange && onHoverChange(null); };
  const onClick = () => {
    if (hoverIdx == null || !onPin) return;
    onPin({
      idx: hoverIdx, t: hoverIdx * dt,
      vPrimary: primary[hoverIdx],
      vCompare: compare ? compare.points[hoverIdx] : null,
      vBest: bestCompare ? bestCompare.points[hoverIdx] : null,
    });
  };

  const yTicks = [0, 25, 50, 75, 100];
  const xTicks = [];
  for (let s = 0; s <= duration; s += 1) xTicks.push(s);

  const activeIdx = pinned ? pinned.idx : hoverIdx;
  const gradId = `gfill-${metric}-${useMemo(() => Math.random().toString(36).slice(2, 7), [])}`;

  return (
    <svg ref={svgRef} width={W} height={H} viewBox={`0 0 ${W} ${H}`}
         style={{ display: 'block', cursor: onPin ? 'crosshair' : 'default' }}
         onMouseMove={onMove} onMouseLeave={onLeave} onClick={onClick}>
      <defs>
        <linearGradient id={gradId} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor={metricColor} stopOpacity="0.35" />
          <stop offset="55%" stopColor={metricColor} stopOpacity="0.10" />
          <stop offset="100%" stopColor={metricColor} stopOpacity="0" />
        </linearGradient>
        <pattern id={`stripe-${gradId}`} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="6" stroke={metricColor} strokeOpacity="0.10" strokeWidth="2" />
        </pattern>
        <clipPath id={`above-${gradId}`}>
          <rect x={PAD_L} y={PAD_T} width={innerW} height={(yAt(50) - PAD_T)} />
        </clipPath>
        <clipPath id={`below-${gradId}`}>
          <rect x={PAD_L} y={yAt(50)} width={innerW} height={(PAD_T + innerH - yAt(50))} />
        </clipPath>
      </defs>

      {yTicks.map((t) => (
        <line key={t} x1={PAD_L} x2={W - PAD_R} y1={yAt(t)} y2={yAt(t)}
              stroke={t === 50 ? 'var(--rule-strong)' : 'var(--rule)'}
              strokeDasharray={t === 50 ? '0' : '2 3'}
              strokeWidth={t === 50 ? 1 : 0.6} />
      ))}
      <text x={PAD_L - 6} y={yAt(50) + 3} textAnchor="end" fontFamily="var(--font-mono)"
            fontSize="10" fill="var(--ink-3)">50</text>
      {[0, 100].map((t) => (
        <text key={t} x={PAD_L - 6} y={yAt(t) + 3} textAnchor="end"
              fontFamily="var(--font-mono)" fontSize="10" fill="var(--ink-4)">{t}</text>
      ))}

      {xTicks.map((s) => (
        <g key={s}>
          <line x1={xAt(s / dt)} x2={xAt(s / dt)} y1={PAD_T + innerH} y2={PAD_T + innerH + 4} stroke="var(--rule)" />
          {(s % (compact ? 5 : 1) === 0) && (
            <text x={xAt(s / dt)} y={PAD_T + innerH + 16} textAnchor="middle"
                  fontFamily="var(--font-mono)" fontSize="10" fill="var(--ink-3)">{s}s</text>
          )}
        </g>
      ))}

      {compare && compareIsReal && (
        <path d={buildPath(compare.points)} fill="none"
              stroke="var(--ink-4)" strokeWidth="1.25"
              strokeDasharray="4 3" opacity="0.85" />
      )}
      {compare && !compareIsReal && (
        <path d={buildPath(compare.points)} fill="none"
              stroke="var(--ink-4)" strokeWidth="1"
              strokeDasharray="2 4" opacity="0.30" />
      )}
      {compare && compareLabel && (
        <text
          x={W - PAD_R} y={yAt(compare.points[N - 1]) - 6}
          textAnchor="end"
          fontFamily="var(--font-mono)" fontSize="10"
          fill={compareIsReal ? 'var(--ink-3)' : 'var(--ink-4)'}>
          {compareLabel}
        </text>
      )}
      {bestCompare && (
        <path d={buildPath(bestCompare.points)} fill="none"
              stroke="var(--ink-4)" strokeWidth="1" opacity="0.35" />
      )}

      {showAreaFill && (
        <>
          <path d={buildArea(primary)} fill={`url(#${gradId})`} clipPath={`url(#above-${gradId})`} />
          <path d={buildArea(primary)} fill={`url(#stripe-${gradId})`} clipPath={`url(#below-${gradId})`} />
        </>
      )}

      <path d={buildPath(primary)} fill="none" stroke={metricColor} strokeWidth="2"
            strokeLinejoin="round" strokeLinecap="round" />

      {peaks.map((p, i) => (
        <g key={i} transform={`translate(${xAt(p.idx)}, ${yAt(primary[p.idx])})`}>
          <circle r={4.5} fill="var(--bg-elev)" stroke={p.type === 'dip' ? 'var(--neg)' : 'var(--pos)'} strokeWidth="1.5" />
          <circle r={1.5} fill={p.type === 'dip' ? 'var(--neg)' : 'var(--pos)'} />
        </g>
      ))}

      {annotations.map((a, i) => (
        <g key={i} transform={`translate(${xAt(a.idx)}, ${PAD_T - 4})`}>
          <line y1="0" y2={innerH + 4} stroke="var(--rule)" strokeDasharray="1 3" />
          <text y="-6" textAnchor="middle" fontFamily="var(--font-mono)" fontSize="9.5" fill="var(--ink-3)">{a.label}</text>
        </g>
      ))}

      {activeIdx != null && (
        <g>
          <line x1={xAt(activeIdx)} x2={xAt(activeIdx)} y1={PAD_T} y2={PAD_T + innerH}
                stroke={pinned ? 'var(--accent)' : 'var(--ink-4)'} strokeWidth={pinned ? 1.5 : 1} strokeDasharray={pinned ? '0' : '3 3'} />
          <circle cx={xAt(activeIdx)} cy={yAt(primary[activeIdx])} r="5"
                  fill={metricColor} stroke="var(--bg-elev)" strokeWidth="2" />
          {compare && (
            <circle cx={xAt(activeIdx)} cy={yAt(compare.points[activeIdx])} r="3.5"
                    fill="var(--ink-4)" stroke="var(--bg-elev)" strokeWidth="1.5" />
          )}
        </g>
      )}
    </svg>
  );
}

export function MiniGraph({ points, color = 'var(--m-composite)', width = 180, height = 56, compare = null, fill = true }) {
  const N = points.length;
  const xAt = (i) => 2 + (i / (N - 1)) * (width - 4);
  const yAt = (v) => 4 + (1 - v / 100) * (height - 8);
  let d = `M ${xAt(0)} ${yAt(points[0])}`;
  for (let i = 1; i < N; i++) d += ` L ${xAt(i)} ${yAt(points[i])}`;
  const area = d + ` L ${xAt(N - 1)} ${yAt(50)} L ${xAt(0)} ${yAt(50)} Z`;
  let cmp = '';
  if (compare) {
    cmp = `M ${xAt(0)} ${yAt(compare[0])}`;
    for (let i = 1; i < N; i++) cmp += ` L ${xAt(i)} ${yAt(compare[i])}`;
  }
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
      <line x1="0" x2={width} y1={yAt(50)} y2={yAt(50)} stroke="var(--rule)" strokeDasharray="2 2" />
      {fill && <path d={area} fill={color} opacity="0.10" />}
      {cmp && <path d={cmp} stroke="var(--ink-4)" strokeDasharray="3 2" strokeWidth="1" fill="none" />}
      <path d={d} stroke={color} strokeWidth="1.5" fill="none" strokeLinejoin="round" />
    </svg>
  );
}

export function scoreColor(v) {
  if (v >= 70) return 'var(--pos)';
  if (v >= 55) return 'var(--m-memory)';
  if (v >= 45) return 'var(--ink-2)';
  return 'var(--neg)';
}

export function Swatch({ color, w = 10, h = 2 }) {
  return <span className="sw" style={{ width: w, height: h, background: color, display: 'inline-block', borderRadius: 1 }} />;
}
