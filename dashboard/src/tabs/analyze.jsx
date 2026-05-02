import React, { useState, useMemo, useEffect } from 'react';
import {
  TRIBE,
  setActiveCategory,
  mapThemeToCompetitorCategory,
  labelForSubCategory,
  listProductTypeChoices,
} from '../lib/data.js';
import { TribeGraph } from '../components/graph.jsx';
import { PeaksDipsCard } from '../components/peaks-dips.jsx';
import { NeuroPanel } from '../components/neuro-panel.jsx';

// Plain-language explanations for the status pill on each ad card. The pill
// itself is short (chip-sized); the tooltip carries the longer explanation.
const STATUS_PILL = {
  scored: { label: 'Neuro', tooltip: 'Full TRIBE neural-prediction profile available — graph + peaks/dips + 7-dim neuro panel render for this ad.' },
  'event-logged': { label: 'Beats', tooltip: 'Per-second creative event log (shot, voiceover, overlay) extracted via Gemini Vision — timeline shows the beats but no neuro graph yet.' },
  'metadata-only': { label: 'Listing', tooltip: 'Meta Ads Library card data only — brand, hook, format, days running. No deeper analysis yet.' },
};

const FORMAT_LABEL = {
  video: 'video',
  image: 'image',
  carousel: 'carousel',
  dco: 'dynamic',
  gif: 'gif',
};

// Category-scope banner. Lifted to the top so the user always knows what
// universe Analyze is filtering against — was previously buried in the
// step header where it read like a theme name, not a scope.
function CategoryBanner({ scopeLabel, broadened, parentLabel, theme, cohort, scoredCount }) {
  return (
    <div className="cat-banner">
      <div>
        <div className="t-meta-mono">Showing competitor ads for</div>
        <div className="cat-banner-title">
          <span className="cat-name">{scopeLabel}</span>
          {theme && <span className="cat-from">from theme “{theme.core}”</span>}
        </div>
        {broadened && parentLabel && (
          <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>
            ⓘ Too few ads in {scopeLabel} alone — broadened to all {parentLabel} ads.
          </div>
        )}
      </div>
      <div className="cat-banner-stats">
        <div>
          <div className="num-strong">{cohort.length}</div>
          <div className="t-meta-mono">competitor ads</div>
        </div>
        {scoredCount > 0 && (
          <div>
            <div className="num-strong">{scoredCount}</div>
            <div className="t-meta-mono">with neuro graph</div>
          </div>
        )}
      </div>
    </div>
  );
}

function Thumb({ thumb, id, brand, size = 64 }) {
  if (thumb && thumb.startsWith('http')) {
    return (
      <div style={{
        width: size, height: size, borderRadius: 10,
        background: `url(${thumb}) center/cover`,
        flexShrink: 0,
      }} />
    );
  }
  return (
    <div style={{
      width: size, height: size, borderRadius: 10,
      background: '#94a3b8', color: 'white',
      fontWeight: 600, fontSize: 11, letterSpacing: 0.04,
      display: 'flex', alignItems: 'center', justifyContent: 'center',
      flexShrink: 0,
    }}>
      {(brand || String(id)).slice(0, 8).toUpperCase()}
    </div>
  );
}

function AdCard({ ad, onOpen }) {
  const score = ad.curves
    ? Math.round(ad.curves.composite.reduce((s, v) => s + v, 0) / ad.curves.composite.length)
    : null;
  const pill = STATUS_PILL[ad.tribeStatus] || { label: ad.tribeStatus, tooltip: '' };
  const fmt = FORMAT_LABEL[ad.format] || ad.format || '';
  // Only TRIBE-scored ads open the deep-analysis modal. Other cards are
  // visible but disabled — opening them with no neuro data would mislead the
  // marketer with a flat baseline graph and empty peaks/dips.
  const isClickable = ad.tribeStatus === 'scored';
  const handleClick = isClickable ? () => onOpen(ad) : undefined;
  const disabledTitle =
    'TRIBE not scored yet — open once this ad has a neuro profile.';
  return (
    <button
      className={'ad-card' + (isClickable ? '' : ' ad-card-disabled')}
      onClick={handleClick}
      disabled={!isClickable}
      title={isClickable ? '' : disabledTitle}
    >
      <Thumb thumb={ad.thumb} id={ad.id} brand={ad.brand} size={72} />
      <div className="ad-card-body">
        <div className="t-meta-mono">
          <b style={{ color: 'var(--ink-2)', fontWeight: 600 }}>{ad.brand}</b>
          {fmt && <> · {fmt}</>}
          {' · '}{ad.daysRunning}d
          {ad.familySize > 1 && <> · ×{ad.familySize}</>}
        </div>
        <div className="ad-card-title">{ad.hook || ad.title || ad.id}</div>
        <div className="ad-card-foot">
          <span className={`pill pill-${ad.tribeStatus}`} title={pill.tooltip}>
            {pill.label}
          </span>
          <div className="mono ad-card-score" style={{ color: score == null ? 'var(--ink-4)' : 'var(--ink)' }}>
            {score == null ? '—' : score}
          </div>
        </div>
      </div>
    </button>
  );
}

function AdDetail({ ad, onClose }) {
  const [metric, setMetric] = useState('attention');
  const [hover, setHover] = useState(null);
  const [pinned, setPinned] = useState(null);
  const metricObj = TRIBE.METRICS.find((m) => m.id === metric);

  // Resolve the hover content. Prefer Gemini-Vision rephrase from the nearest
  // peak/dip if the hover lands within ~1s of a known peak/dip — that's where
  // we have rich content. Otherwise fall back to the per-second event-log row
  // and the static template.
  const findVisionNear = (info) => {
    if (!info || !ad?.summaries) return null;
    const summary = ad.summaries[metric];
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
    if (!info || !ad?.timeline) return null;
    const row = ad.timeline[info.idx];
    if (!row) return null;
    const nearby = findVisionNear(info);
    if (nearby?.vision) {
      return {
        what: nearby.vision.what_actually_happened,
        why: nearby.vision.why_likely,
        cohort: nearby.vision.cohort_note,
        source: 'vision',
      };
    }
    return {
      what: row.what_happened || row.creative_driver || '—',
      patternHint: row.suggested_fix || row.why_it_worked || '—',
      source: 'event-log',
    };
  };

  const info = pinned || hover;
  const reason = reasoningFor(info);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal modal-wide" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div style={{ display: 'flex', gap: 16, alignItems: 'center' }}>
            <Thumb thumb={ad.thumb} id={ad.id} brand={ad.brand} size={72} />
            <div>
              <div className="t-meta-mono">{ad.brand} · {ad.length}s · {ad.daysRunning} days running</div>
              <h3 className="t-section" style={{ fontSize: 18, marginTop: 4 }}>
                {ad.title || ad.id}
              </h3>
              <div className="muted" style={{ marginTop: 4, fontSize: 13.5 }}>“{ad.hook}”</div>
              {!ad.curves && (
                <div className="t-meta-mono" style={{ marginTop: 6, color: 'var(--ink-3)' }}>
                  ⚠ TRIBE not scored yet — graph below uses the category baseline.
                </div>
              )}
            </div>
          </div>
          <button className="btn btn-ghost" onClick={onClose}>✕</button>
        </div>
        <div className="modal-body">
          <div className="metric-pills" style={{ marginBottom: 18 }}>
            {TRIBE.GRAPH_METRICS.map((m) => (
              <button key={m.id} data-active={metric === m.id}
                      onClick={() => { setMetric(m.id); setPinned(null); }}>
                <span className="swatch" style={{ background: m.color }} />
                {m.label}
              </button>
            ))}
          </div>
          <div style={{ position: 'relative' }}>
            <TribeGraph
              width={920} height={320}
              primary={ad.curves ? ad.curves[metric] : new Array(76).fill(50)}
              compare={{ points: TRIBE.CATEGORY_AVG[metric] || new Array(76).fill(50) }}
              compareIsReal={TRIBE.CATEGORY_AVG_META.hasCurves}
              compareLabel={
                TRIBE.CATEGORY_AVG_META.hasCurves
                  ? `category avg · n=${TRIBE.CATEGORY_AVG_META.n}${TRIBE.CATEGORY_AVG_META.n < 4 ? ' (directional)' : ''}`
                  : 'no cohort scored yet'
              }
              metric={metric}
              metricColor={metricObj.color}
              onHoverChange={setHover} onPin={setPinned} pinned={pinned}
            />
            {info && reason && (
              <div className="gtip" style={{
                left: Math.min(660, 48 + (info.idx / 75) * 850 + 14), top: 12,
                borderColor: pinned ? 'var(--accent)' : 'var(--rule)',
              }}>
                <div className="head">
                  <span className="t">{info.t.toFixed(1)}s</span>
                  <span className="v" style={{ color: metricObj.color }}>{info.vPrimary?.toFixed(0)}</span>
                </div>
                <div className="t-meta-mono" style={{ color: 'var(--ink-3)', marginBottom: 4 }}>
                  {reason.source === 'vision' ? 'Gemini Vision · directional only' : 'Co-occurring at this beat'}
                </div>
                <div className="why">{reason.what}</div>
                {reason.why && (
                  <div style={{ fontSize: 12.5, color: 'var(--ink-3)', marginTop: 6, lineHeight: 1.5 }}>
                    {reason.why}
                  </div>
                )}
                <div className="delta-row">
                  <span><span className={'delta ' + (info.vPrimary >= 50 ? 'pos' : 'neg')}>
                    {(info.vPrimary - 50 >= 0 ? '+' : '') + (info.vPrimary - 50).toFixed(0)}
                  </span> vs baseline</span>
                  {info.vCompare != null && TRIBE.CATEGORY_AVG_META.hasCurves && (
                    <span><span className={'delta ' + (info.vPrimary >= info.vCompare ? 'pos' : 'neg')}>
                      {(info.vPrimary - info.vCompare >= 0 ? '+' : '') + (info.vPrimary - info.vCompare).toFixed(0)}
                    </span> vs cohort</span>
                  )}
                </div>
                {reason.cohort && (
                  <div className="pinned-hint">{reason.cohort}</div>
                )}
                {reason.patternHint && !reason.cohort && (
                  <div className="pinned-hint">{reason.patternHint}</div>
                )}
              </div>
            )}
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 12 }}>
            <span className="t-meta-mono">
              Solid — this ad. Dashed — {TRIBE.CATEGORY_AVG_META.hasCurves
                ? `cohort, n=${TRIBE.CATEGORY_AVG_META.n}`
                : 'no cohort yet (line is a 50 baseline)'}.
            </span>
            {pinned && <button className="btn btn-ghost" style={{ height: 26 }} onClick={() => setPinned(null)}>Unpin</button>}
          </div>

          {ad.summaries && (
            <PeaksDipsCard summaries={ad.summaries} metric={metric} />
          )}
          {ad.profile && (
            <NeuroPanel profile={ad.profile} />
          )}
        </div>
      </div>
    </div>
  );
}

function CompetitorAdsView({ cohort, onOpen }) {
  if (cohort.length === 0) {
    return (
      <div className="muted" style={{ padding: 32, textAlign: 'center' }}>
        No competitors in this category yet.
      </div>
    );
  }
  // TRIBE-scored first, then event-logged, then metadata-only — within each
  // tier sorted by days running so long-runners surface.
  const sorted = [...cohort].sort((a, b) => {
    const order = { scored: 0, 'event-logged': 1, 'metadata-only': 2 };
    const ax = order[a.tribeStatus] ?? 3;
    const bx = order[b.tribeStatus] ?? 3;
    if (ax !== bx) return ax - bx;
    return (b.daysRunning || 0) - (a.daysRunning || 0);
  });
  return (
    <div className="ad-grid">
      {sorted.map((ad) => <AdCard key={ad.id} ad={ad} onOpen={onOpen} />)}
    </div>
  );
}

function CategoryInsightsView() {
  const p = TRIBE.PATTERNS;
  return (
    <div className="insights-view">
      <div className="t-meta" style={{ marginBottom: 16 }}>
        Synthesised across {p.nAds || 0} analysed ad{p.nAds === 1 ? '' : 's'} in this category
        {p.flag === 'exploratory' && (
          <span style={{ marginLeft: 12, padding: '2px 8px', borderRadius: 999, background: 'var(--bg-inset)', fontSize: 11, color: 'var(--ink-3)' }}>
            exploratory · n&lt;10
          </span>
        )}
      </div>

      {p.flag === 'exploratory' && (
        <div className="muted" style={{ marginBottom: 24, padding: '10px 14px', background: 'var(--bg-inset)', borderRadius: 8, fontSize: 12.5 }}>
          Small sample. Treat patterns below as exploratory — the 95% CIs are wide.
        </div>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 32 }}>
        <div>
          <div className="t-meta" style={{ fontWeight: 600, color: 'var(--pos)', marginBottom: 12 }}>
            What recurs in winning ads
          </div>
          {(!p.works || p.works.length === 0) && <div className="muted" style={{ fontSize: 12.5 }}>No signals yet.</div>}
          {p.works?.map((rule) => (
            <div key={rule.id} className="pattern-row">
              <div style={{ fontSize: 13.5, fontWeight: 500 }}>{rule.label}</div>
              {rule.note && <div className="muted" style={{ fontSize: 12.5, marginTop: 2 }}>{rule.note}</div>}
              {rule.ci95 && (
                <div className="t-meta-mono" style={{ marginTop: 4, color: 'var(--ink-4)' }}>
                  95% CI: {rule.ci95.lo}–{rule.ci95.hi}% · n={rule.n}
                </div>
              )}
            </div>
          ))}
        </div>
        <div>
          <div className="t-meta" style={{ fontWeight: 600, color: 'var(--neg)', marginBottom: 12 }}>
            Exceptions / mixed signals
          </div>
          {p.exceptions?.map((rule) => (
            <div key={rule.id} className="pattern-row">
              <div style={{ fontSize: 13.5, fontWeight: 500 }}>{rule.label}</div>
              {rule.note && <div className="muted" style={{ fontSize: 12.5, marginTop: 2 }}>{rule.note}</div>}
            </div>
          ))}
          {(!p.exceptions || p.exceptions.length === 0) && (
            <div className="muted" style={{ fontSize: 12.5 }}>No exception signals yet.</div>
          )}
        </div>
      </div>

      {p.dominantPatterns && Object.keys(p.dominantPatterns).length > 0 && (
        <div style={{ marginTop: 36 }}>
          <div className="t-meta" style={{ marginBottom: 12 }}>Dominant patterns across cohort</div>
          <div className="dominant-grid">
            {Object.entries(p.dominantPatterns).map(([dim, vals]) => (
              <div key={dim} className="dominant-cell">
                <div className="t-meta-mono">{dim.replace(/_/g, ' ')}</div>
                <div style={{ marginTop: 4, fontSize: 13 }}>
                  {(vals || []).slice(0, 3).join(' · ')}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {p.examples && p.examples.length > 0 && (
        <details className="disclose" style={{ marginTop: 24 }}>
          <summary>
            <span className="chev">▸</span>
            Example learnings
            <span className="count">{p.examples.length}</span>
          </summary>
          <div className="body" style={{ display: 'grid', gap: 12 }}>
            {p.examples.map((ex, i) => (
              <div key={i} style={{ fontSize: 13, lineHeight: 1.55, color: 'var(--ink-2)' }}>
                {ex}
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}

function ProductTypeChooser({ choices, selected, onSelect }) {
  return (
    <div className="cat-chooser">
      <div className="cat-chooser-chips">
        {choices.map((c) => (
          <button
            key={c.slug}
            data-active={selected === c.slug}
            onClick={() => onSelect(c.slug)}
            title={`${c.count} competitor ad${c.count === 1 ? '' : 's'} analysed in ${c.label}`}
          >
            <span>{c.label}</span>
            <span className="chip-count">{c.count}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

export function AnalyzeTab({ theme }) {
  // Analyze is INDEPENDENT of Discover. We use theme.productType only as the
  // initial chooser value (convenience), but the marketer can pick any
  // category from the chooser without touching Discover.
  const choices = useMemo(() => listProductTypeChoices(TRIBE.COMPETITORS), []);
  const initialSlug = useMemo(() => {
    if (theme) {
      const fromTheme = mapThemeToCompetitorCategory(theme);
      if (choices.find((c) => c.slug === fromTheme)) return fromTheme;
    }
    return choices[0]?.slug || 'sunscreen';
  }, [choices, theme]);
  const [activeSlug, setActiveSlug] = useState(initialSlug);

  // Keep TRIBE.PATTERNS + TRIBE.CATEGORY_AVG in lockstep with the chooser so
  // the Category insights sub-tab and the dashed cohort line both show the
  // active category. PATTERNS is mutated globally on TRIBE; useEffect with a
  // forced reflow via setSubTab keeps stale state from leaking.
  useEffect(() => {
    setActiveCategory(activeSlug);
  }, [activeSlug]);

  // Filter the cohort to the chosen sub-category exactly. No auto-broadening;
  // the chooser already lists only sub-cats with >0 ads, so we always have
  // members. If a specific category is too thin the marketer can pick a
  // broader one from the chip list.
  const cohort = useMemo(
    () => TRIBE.COMPETITORS.filter((c) => c.category === activeSlug),
    [activeSlug]
  );

  const scoredCount = cohort.filter((c) => c.tribeStatus === 'scored').length;
  const [subTab, setSubTab] = useState('ads');
  const [openAd, setOpenAd] = useState(null);

  return (
    <div className="bleed-wide">
      <div className="step">
        <span className="num">02</span><span className="dot">/</span><span className="label">Analyze</span>
      </div>
      <h1 className="t-display">How competitors win this category.</h1>

      <ProductTypeChooser
        choices={choices}
        selected={activeSlug}
        onSelect={(slug) => { setActiveSlug(slug); setSubTab('ads'); }}
      />

      <div className="cat-banner cat-banner-tight">
        <div>
          <div className="t-meta-mono">Showing competitor ads for</div>
          <div className="cat-banner-title">
            <span className="cat-name">{labelForSubCategory(activeSlug)}</span>
          </div>
        </div>
        <div className="cat-banner-stats">
          <div>
            <div className="num-strong">{cohort.length}</div>
            <div className="t-meta-mono">competitor ads</div>
          </div>
          {scoredCount > 0 && (
            <div>
              <div className="num-strong">{scoredCount}</div>
              <div className="t-meta-mono">with neuro graph</div>
            </div>
          )}
        </div>
      </div>

      <div className="sub-tabs">
        <button data-active={subTab === 'ads'} onClick={() => setSubTab('ads')}>
          Competitor ads
          <span className="sub-tab-count">{cohort.length}</span>
        </button>
        <button data-active={subTab === 'insights'} onClick={() => setSubTab('insights')}>
          Category insights
          <span className="sub-tab-count">
            {(TRIBE.PATTERNS.works?.length || 0) + (TRIBE.PATTERNS.exceptions?.length || 0)}
          </span>
        </button>
      </div>

      <div className="sub-tab-body">
        {subTab === 'ads' && <CompetitorAdsView cohort={cohort} onOpen={setOpenAd} />}
        {subTab === 'insights' && <CategoryInsightsView />}
      </div>

      {openAd && <AdDetail ad={openAd} onClose={() => setOpenAd(null)} />}
    </div>
  );
}
