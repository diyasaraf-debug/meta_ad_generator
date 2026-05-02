import React, { useState } from 'react';
import { TRIBE, setActiveCategory, mapThemeToCompetitorCategory } from './lib/data.js';
import { DiscoverTab } from './tabs/discover.jsx';
import { AnalyzeTab } from './tabs/analyze.jsx';
import { CreateTab } from './tabs/create.jsx';
import { ApproveTab } from './tabs/approve.jsx';

const TABS = [
  { id: 'discover', label: 'Discover', n: 1 },
  { id: 'analyze', label: 'Analyze', n: 2 },
  { id: 'create', label: 'Create', n: 3 },
  { id: 'approve', label: 'Approve', n: 4 },
];

function MethodologyDialog({ onClose }) {
  const m = TRIBE.meta.methodology;
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div>
            <div className="t-meta-mono">Methodology</div>
            <h3 className="t-section" style={{ fontSize: 18, marginTop: 4 }}>
              {m?.headline || 'Directional signal only.'}
            </h3>
          </div>
          <button className="btn btn-ghost" onClick={onClose}>✕</button>
        </div>
        <div className="modal-body">
          {(m?.details || []).map((line, i) => (
            <p key={i} style={{ margin: '0 0 12px', color: 'var(--ink-2)', fontSize: 13.5, lineHeight: 1.6 }}>
              {line}
            </p>
          ))}
          {TRIBE.meta.tribeCoverage && (
            <div style={{ marginTop: 16, padding: 12, background: 'var(--bg-inset)', borderRadius: 8 }}>
              <div className="t-meta-mono" style={{ marginBottom: 6 }}>Coverage today</div>
              <div style={{ fontSize: 13 }}>
                Competitors: <b>{TRIBE.meta.tribeCoverage.competitors.scored}</b> TRIBE-scored ·
                {' '}<b>{TRIBE.meta.tribeCoverage.competitors.eventLogged}</b> event-logged ·
                {' '}<b>{TRIBE.meta.tribeCoverage.competitors.metadataOnly}</b> metadata-only
                {' '}/ {TRIBE.meta.tribeCoverage.competitors.total} total
              </div>
              <div style={{ fontSize: 13, marginTop: 4 }}>
                Our ads scored: <b>{TRIBE.meta.tribeCoverage.ourAds}</b>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export function App() {
  const [tab, setTab] = useState('discover');
  const [activeTheme, setActiveTheme] = useState(TRIBE.THEMES[0]);
  const [methodologyOpen, setMethodologyOpen] = useState(false);

  const handleUseTheme = (theme) => {
    setActiveTheme(theme);
    setActiveCategory(mapThemeToCompetitorCategory(theme));
    setTab('analyze');
  };

  return (
    <div className="app-root">
      <header className="app-header">
        <div className="brand">Tribe</div>
        <nav className="tabs">
          {TABS.map((t) => (
            <button key={t.id} data-active={tab === t.id} onClick={() => setTab(t.id)}>
              <span className="tab-num">{String(t.n).padStart(2, '0')}</span>
              <span className="tab-label">{t.label}</span>
            </button>
          ))}
        </nav>
        <button
          className="confidence-pill"
          onClick={() => setMethodologyOpen(true)}
          title="Click to view methodology and current TRIBE coverage"
        >
          <span className="dot" />
          {TRIBE.meta.confidenceLabel}
        </button>
        {activeTheme && tab !== 'discover' && (
          <div className="active-theme">
            <span className="t-meta-mono">Theme</span>
            <span>{activeTheme.core}</span>
          </div>
        )}
      </header>
      <main>
        {tab === 'discover' && <DiscoverTab onUseTheme={handleUseTheme} />}
        {tab === 'analyze' && <AnalyzeTab theme={activeTheme} />}
        {tab === 'create' && <CreateTab theme={activeTheme} />}
        {tab === 'approve' && <ApproveTab theme={activeTheme} />}
      </main>
      {methodologyOpen && <MethodologyDialog onClose={() => setMethodologyOpen(false)} />}
    </div>
  );
}
