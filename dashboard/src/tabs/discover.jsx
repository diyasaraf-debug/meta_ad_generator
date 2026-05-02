import React, { useState, useMemo } from 'react';
import { TRIBE } from '../lib/data.js';

// Show product types in this order at the top of the spine. Product types not
// listed here fall to the bottom alphabetically. Adjust ordering if Honasa's
// portfolio priority changes. Generic parent labels (Skincare/Haircare/
// Bodycare) sit at the bottom of their respective domains so specifics
// appear first.
const PRODUCT_TYPE_ORDER = [
  'Sunscreen',
  'Face wash',
  'Moisturizer',
  'Serum',
  'Pigmentation serum',
  'Acne treatment',
  'Toner',
  'Barrier cream',
  'Eye cream',
  'Lip balm',
  'Face mask',
  'Skincare',
  'Hair oil',
  'Hair serum',
  'Hair mask',
  'Shampoo',
  'Conditioner',
  'Hair colour',
  'Haircare',
  'Body lotion',
  'Body wash',
  'Deodorant',
  'Shave',
  'Body care',
];

export function DiscoverTab({ onUseTheme }) {
  const [selected, setSelected] = useState(TRIBE.THEMES[0]?.id);
  const t = TRIBE.THEMES.find((x) => x.id === selected) || TRIBE.THEMES[0];

  // Group themes by product type (Sunscreen, Face wash, ...). Within each group
  // sort by frequency descending. Empty groups are skipped. Falls through to
  // 'Other' when no product type matched.
  const grouped = useMemo(() => {
    const buckets = new Map();
    for (const th of TRIBE.THEMES) {
      const pt = th.productType || 'Other';
      if (!buckets.has(pt)) buckets.set(pt, []);
      buckets.get(pt).push(th);
    }
    for (const arr of buckets.values()) {
      arr.sort((a, b) => (b.frequency || 0) - (a.frequency || 0));
    }
    const sortedKeys = [
      ...PRODUCT_TYPE_ORDER.filter((k) => buckets.has(k)),
      ...[...buckets.keys()].filter((k) => !PRODUCT_TYPE_ORDER.includes(k)).sort(),
    ];
    return sortedKeys.map((k) => [k, buckets.get(k)]);
  }, []);

  if (!t) {
    return <div className="bleed"><p className="muted">No themes loaded.</p></div>;
  }

  return (
    <div className="bleed">
      <div className="step">
        <span className="num">01</span>
        <span className="dot">/</span>
        <span className="label">Discover</span>
      </div>
      <h1 className="t-display">Pick a problem worth solving.</h1>
      <p className="t-meta" style={{ marginTop: 14, fontSize: 14, maxWidth: 560 }}>
        Mined from {t && TRIBE.THEMES.reduce((s, x) => s + (x.units || 0), 0).toLocaleString()} community posts.
        Sorted by frequency.
      </p>

      <div style={{ display: 'grid', gridTemplateColumns: '300px 1fr', gap: 56, marginTop: 48, alignItems: 'start' }}>
        <div className="spine">
          {grouped.map(([cat, themes]) => {
            // Default: only the group containing the active theme is open;
            // the rest stay collapsed so the spine is scannable. Marketer
            // can click headers to toggle.
            const containsActive = themes.some((th) => th.id === selected);
            return (
              <details key={cat} className="spine-group" open={containsActive}>
                <summary className="spine-section">
                  <span className="chev">▸</span>
                  <span>{cat}</span>
                  <span className="spine-section-count">{themes.length}</span>
                </summary>
                {themes.map((th) => (
                  <button
                    key={th.id}
                    data-active={selected === th.id}
                    onClick={() => setSelected(th.id)}
                    title={`${(th.frequency * 100).toFixed(0)}% of mined Reddit units belong to this theme`}
                  >
                    <span className="label">{th.core}</span>
                    <span className="freq">{(th.frequency * 100).toFixed(0)}%</span>
                  </button>
                ))}
              </details>
            );
          })}
        </div>

        <div className="fade-in" key={selected}>
          <h2 className="t-display" style={{ fontSize: 28 }}>{t.core}</h2>
          <p style={{ fontSize: 17, lineHeight: 1.5, marginTop: 18, color: 'var(--ink)', maxWidth: 580 }}>
            “{t.pain || '(theme-level voice not yet enriched — Step 3)'}”
          </p>
          {t.why && (
            <p className="muted" style={{ marginTop: 18, maxWidth: 580 }}>{t.why}</p>
          )}

          <button
            className="btn btn-primary btn-lg"
            style={{ marginTop: 28 }}
            onClick={() => onUseTheme(t)}
            title="Routes to Analyze (cohort scoped to this product type). Veo is not triggered — that runs from Approve."
          >
            Use this theme  →
          </button>

          {t.depth && (t.depth.physical || t.depth.emotional || t.depth.sensory || t.depth.social) && (
            <details className="disclose">
              <summary>
                <span className="chev">▸</span>
                Deeper reasoning
                <span className="count">4 dimensions</span>
              </summary>
              <div className="body" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 24, marginTop: 4 }}>
                {[
                  ['Physical', t.depth.physical],
                  ['Emotional', t.depth.emotional],
                  ['Sensory', t.depth.sensory],
                  ['Social', t.depth.social],
                ].map(([k, v], i) => (
                  <div key={i}>
                    <div className="t-meta" style={{ marginBottom: 6, fontWeight: 600, color: 'var(--ink-2)' }}>{k}</div>
                    <div style={{ fontSize: 13.5, lineHeight: 1.55, color: 'var(--ink-2)' }}>{v || '—'}</div>
                  </div>
                ))}
              </div>
            </details>
          )}

          {t.quotes && t.quotes.length > 0 && (
            <details className="disclose">
              <summary>
                <span className="chev">▸</span>
                Voice of the user
                <span className="count">{t.quotes.length} quotes</span>
              </summary>
              <div className="body" style={{ display: 'grid', gap: 18 }}>
                {t.quotes.map((q, i) => (
                  <blockquote key={i} className="quote">
                    {q.text}
                    {q.sub && <span className="src">{q.sub}</span>}
                  </blockquote>
                ))}
              </div>
            </details>
          )}

          {t.subPains && t.subPains.length > 0 && (
            <details className="disclose">
              <summary>
                <span className="chev">▸</span>
                Sub-pains
                <span className="count">{t.subPainsTotal || t.subPains.length} clustered</span>
              </summary>
              <div className="body" style={{ display: 'grid', gap: 12 }}>
                {t.subPains.map((sp) => (
                  <div key={sp.id} style={{ display: 'flex', justifyContent: 'space-between', gap: 16, alignItems: 'flex-start' }}>
                    <div style={{ fontSize: 13.5, lineHeight: 1.55, color: 'var(--ink-2)' }}>“{sp.voice}”</div>
                    <div className="t-meta-mono" style={{ flexShrink: 0, color: 'var(--ink-3)' }}>cluster {sp.size}</div>
                  </div>
                ))}
              </div>
            </details>
          )}

          {t.products && t.products.length > 0 && (
            <details className="disclose">
              <summary>
                <span className="chev">▸</span>
                Matched products
                <span className="count">{t.products.length}</span>
              </summary>
              <div className="body" style={{ display: 'grid', gap: 8 }}>
                {t.products.map((p, i) => (
                  <div key={i} style={{ display: 'flex', justifyContent: 'space-between', gap: 16 }}>
                    <div>
                      <div style={{ fontSize: 13.5 }}>{p.name}</div>
                      <div className="t-meta-mono" style={{ color: 'var(--ink-3)' }}>{p.brand}</div>
                    </div>
                    <div className="mono" style={{ fontVariantNumeric: 'tabular-nums', color: 'var(--ink-2)' }}>
                      {Number(p.score).toFixed(2)}
                    </div>
                  </div>
                ))}
              </div>
            </details>
          )}

          {t.keyPhrases && t.keyPhrases.length > 0 && (
            <details className="disclose">
              <summary>
                <span className="chev">▸</span>
                Repeated phrases
                <span className="count">{t.keyPhrases.length}</span>
              </summary>
              <div className="body" style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                {t.keyPhrases.map((p, i) => (
                  <span key={i} style={{ fontSize: 13, padding: '6px 12px', background: 'var(--bg-inset)', borderRadius: 16, color: 'var(--ink-2)' }}>
                    “{p}”
                  </span>
                ))}
              </div>
            </details>
          )}
        </div>
      </div>
    </div>
  );
}
