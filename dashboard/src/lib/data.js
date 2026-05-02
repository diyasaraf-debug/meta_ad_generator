// Adapter: takes data/dashboard.json (produced by tools/dashboard_data.py) and
// exposes the TRIBE.* shape the JSX prototype was written against.
//
// The original prototype's TRIBE namespace was a mock fixture. This file replaces
// that fixture with real pipeline data. Where a field hasn't been wired yet
// (e.g. theme.depth — produced by Step 3 Gemini enrichment), we surface the
// dashboard.json placeholder so the UI degrades gracefully.

import dashboard from 'virtual:dashboard-data';

const N = dashboard.timelinePoints || 76;

// ── helpers ─────────────────────────────────────────────────────────────────

function flatLine(value = 50) {
  return new Array(N).fill(value);
}

// Pick a category to show on Analyze/Create/Approve when no theme is selected.
// Sunscreen first because that's the only category with TRIBE coverage today.
function pickDefaultCategory(themes) {
  const t = themes.find((th) => th.category === 'Skincare') || themes[0];
  return mapThemeToCompetitorCategory(t);
}

// Theme categories are marketer-facing buckets (Skincare/Haircare/Bodycare).
// Competitor categories are sub-buckets (sunscreen/skincare-acne/...).
// Theme product types are the finest-grained user-facing label (Sunscreen,
// Face wash, Hair oil, ...). We resolve the cohort scope in this order:
//   1. theme.productType → matching competitor sub-category (preferred)
//   2. specific-keyword regex on core_theme → specific sub-category
//   3. theme.category → dominant child sub-category (parent fallback)
const PRODUCT_TYPE_TO_SUBCAT = {
  'Sunscreen': 'sunscreen',
  'Acne treatment': 'skincare-acne',
  'Pigmentation serum': 'skincare-pigmentation',
  'Moisturizer': 'skincare-hydration',
  'Barrier cream': 'skincare-sensitive',
  'Hair oil': 'haircare-fall',
  'Hair serum': 'haircare-damage',
  'Hair mask': 'haircare-damage',
  'Body lotion': 'bodycare',
  'Body wash': 'bodycare',
  'Body care': 'bodycare',
  'Deodorant': 'bodycare',
};

const PARENT_TO_DOMINANT_CHILD = {
  Haircare: 'haircare-fall',
  Skincare: 'sunscreen',
  Bodycare: 'bodycare',
};

function mapThemeToCompetitorCategory(theme) {
  if (!theme) return 'sunscreen';
  // Pass 1: productType direct lookup
  const sub = PRODUCT_TYPE_TO_SUBCAT[theme.productType];
  if (sub) return sub;
  // Pass 2: keyword regex on core_theme
  const txt = (theme.core || '').toLowerCase();
  if (/sun|spf|tan/.test(txt)) return 'sunscreen';
  if (/acne|pimple|breakout/.test(txt)) return 'skincare-acne';
  if (/pigment|dark spot|melasma/.test(txt)) return 'skincare-pigmentation';
  if (/hydrat|dry|dehydrat/.test(txt)) return 'skincare-hydration';
  if (/sensitive|red/.test(txt)) return 'skincare-sensitive';
  if (/fall|loss|thin/.test(txt)) return 'haircare-fall';
  if (/curl|frizz|damage/.test(txt)) return 'haircare-damage';
  if (/body|stretch|odor|sweat/.test(txt)) return 'bodycare';
  // Pass 3: parent → dominant child
  return PARENT_TO_DOMINANT_CHILD[theme.category] || 'sunscreen';
}

// Filter the competitor universe to the cohort that matches a theme.
//
//   1. If theme.productType is a parent label (Haircare/Skincare/Bodycare),
//      skip the specific filter and use the parent filter directly. The
//      banner will not say "broadened" because the user explicitly picked
//      a parent-level theme.
//   2. Otherwise try the specific sub-category. If that yields too few ads
//      (<minSize), auto-broaden to the parent category and flag it.
//
// Returns {ads, scope, broadened} so the UI can disclose what happened.
const PARENT_LABELS = new Set(['Skincare', 'Haircare', 'Bodycare']);

function parentFilter(parentLower, allCompetitors) {
  return allCompetitors.filter((c) => {
    const cc = (c.category || '').toLowerCase();
    if (parentLower === 'skincare') return cc.startsWith('skincare') || cc === 'sunscreen';
    if (parentLower === 'haircare') return cc.startsWith('haircare');
    if (parentLower === 'bodycare') return cc === 'bodycare';
    return false;
  });
}

function cohortForTheme(theme, allCompetitors, minSize = 3) {
  if (!theme) return { ads: allCompetitors, scope: 'all', broadened: false };

  // Case 1: theme is at parent level (no specific product-type match earlier).
  // Don't try a specific sub-cat — we know it's a generic theme.
  if (PARENT_LABELS.has(theme.productType)) {
    const parentLower = (theme.category || theme.productType || '').toLowerCase();
    const ads = parentFilter(parentLower, allCompetitors);
    return { ads, scope: parentLower, broadened: false };
  }

  // Case 2: specific product type → try sub-cat, broaden on thin cohort
  const sub = mapThemeToCompetitorCategory(theme);
  const subAds = allCompetitors.filter((c) => c.category === sub);
  if (subAds.length >= minSize) {
    return { ads: subAds, scope: sub, broadened: false };
  }
  const parentLower = (theme.category || '').toLowerCase();
  const parentAds = parentFilter(parentLower, allCompetitors);
  return {
    ads: parentAds.length > subAds.length ? parentAds : subAds,
    scope: parentAds.length > subAds.length ? parentLower : sub,
    broadened: parentAds.length > subAds.length,
  };
}

// ── shape the TRIBE namespace ───────────────────────────────────────────────

export const TRIBE = {
  meta: {
    timelinePoints: N,
    duration: dashboard.duration,
    baseline: dashboard.baseline,
    compositeWeights: dashboard.compositeWeights,
    generatedAt: dashboard.generatedAt,
    confidenceLabel: dashboard.confidenceLabel || 'directional signal only',
    methodology: dashboard.methodology || null,
    tribeCoverage: dashboard.tribeCoverage || null,
  },

  METRICS: dashboard.METRICS,
  // Metric pills for graphs exclude Composite — it's a synthesised blend, not
  // a real TRIBE dimension, and cluttered the chooser. Composite stays as a
  // top-level score in Create / Approve verdict strips. The full breakdown
  // (including Composite) is still in NeuroPanel for power users.
  GRAPH_METRICS: dashboard.METRICS.filter((m) => m.id !== 'composite'),

  THEMES: dashboard.THEMES,

  COMPETITORS: dashboard.COMPETITORS,

  // Patterns are nested by competitor sub-category in dashboard.json.
  // Components read TRIBE.PATTERNS as a flat object — surface the active
  // category's patterns. The router updates this when the active theme
  // changes (see app.jsx).
  PATTERNS: { works: [], hurts: [], exceptions: [], nAds: 0, flag: 'exploratory' },

  // CATEGORY_AVG[metric] is per-metric, flat. Wire to the active category's
  // averaged curves; missing categories fall back to a flat baseline so graphs
  // still render rather than crash.
  CATEGORY_AVG: {},

  // Cohort size for the currently active category. The graph component reads
  // this so the dashed compare line carries an honest "n=1, directional" label
  // rather than implying a real cohort average where none exists.
  CATEGORY_AVG_META: { n: 0, memberIds: [], hasCurves: false },

  // OUR_AD_BASELINE / buildOurAd are prototype helpers (Gaussian-bump synthesis).
  // In production our ads come from TRIBE-scored video curves directly. We expose
  // the first our-ad's curves as the baseline; buildOurAd is a passthrough that
  // ignores bumps and returns curves that match what the metric pills expect.
  OUR_AD_BASELINE: dashboard.OUR_ADS[0]?.curves || {
    attention: flatLine(),
    emotion: flatLine(),
    memory: flatLine(),
    intent: flatLine(),
    composite: flatLine(),
  },

  buildOurAd(profile) {
    // The prototype called this with a "bumps" profile and got curves back.
    // We have real curves; ignore bumps and return them. The Create tab's
    // objective toggle won't visibly change the graph until Step 7 (variations
    // engine) is wired — that's expected.
    if (profile && profile.attention && Array.isArray(profile.attention)) {
      return profile;
    }
    return dashboard.OUR_ADS[0]?.curves || {
      attention: flatLine(), emotion: flatLine(), memory: flatLine(),
      intent: flatLine(), composite: flatLine(),
    };
  },
};

// ── routing helpers exposed to app.jsx ──────────────────────────────────────

export function setActiveCategory(categoryKey) {
  const patterns = dashboard.PATTERNS_BY_CATEGORY[categoryKey] || {
    works: [], hurts: [], exceptions: [], nAds: 0, flag: 'exploratory',
  };
  TRIBE.PATTERNS = patterns;

  const avgEntry = dashboard.CATEGORY_AVG_BY_CATEGORY[categoryKey];
  if (avgEntry) {
    TRIBE.CATEGORY_AVG = avgEntry.curves;
    TRIBE.CATEGORY_AVG_META = {
      n: avgEntry.n || 0,
      memberIds: avgEntry.memberIds || [],
      hasCurves: true,
    };
  } else {
    // No cohort average for this category yet — emit flat baselines so graphs
    // still render. The compare line sits on the 50 baseline and we mark
    // hasCurves=false so the UI can hide / muted-style the dashed line.
    TRIBE.CATEGORY_AVG = {};
    for (const m of dashboard.METRICS) {
      TRIBE.CATEGORY_AVG[m.id] = flatLine();
    }
    TRIBE.CATEGORY_AVG_META = { n: 0, memberIds: [], hasCurves: false };
  }
}

// Marketer-facing labels for the raw competitor sub-category strings the
// scrape pipeline emits. Keep in sync with the categories in
// 2_competitors/analyze_creative.py. Anything not listed falls through to
// title-case of the raw string.
const SUB_CATEGORY_LABELS = {
  'sunscreen': 'Sunscreen',
  'skincare-acne': 'Acne',
  'skincare-pigmentation': 'Pigmentation',
  'skincare-hydration': 'Hydration',
  'skincare-sensitive': 'Sensitive skin',
  'skincare-anti-aging': 'Anti-aging',
  'haircare-fall': 'Hair fall',
  'haircare-damage': 'Hair damage',
  'haircare-curl': 'Curls',
  'bodycare': 'Body care',
  'mens-grooming': 'Men’s grooming',
  'makeup': 'Makeup',
  'fragrance': 'Fragrance',
  'other': 'Other',
};

function labelForSubCategory(slug) {
  if (!slug) return 'Uncategorised';
  if (SUB_CATEGORY_LABELS[slug]) return SUB_CATEGORY_LABELS[slug];
  return slug.replace(/-/g, ' ').replace(/^./, (c) => c.toUpperCase());
}

// Build the chip list for Analyze: every sub-category present in competitors,
// sorted by count desc. Drops 'none'/empty categories.
function listProductTypeChoices(competitors) {
  const counts = new Map();
  for (const c of competitors) {
    const cat = c.category || 'other';
    if (cat === 'none' || cat === '') continue;
    counts.set(cat, (counts.get(cat) || 0) + 1);
  }
  return Array.from(counts.entries())
    .sort((a, b) => b[1] - a[1])
    .map(([slug, count]) => ({
      slug,
      label: labelForSubCategory(slug),
      count,
    }));
}

export const DASHBOARD = dashboard;
export {
  mapThemeToCompetitorCategory,
  pickDefaultCategory,
  cohortForTheme,
  labelForSubCategory,
  listProductTypeChoices,
};

// Initialize with a sensible default so a tab that mounts before app.jsx
// dispatches setActiveCategory still has something to render.
setActiveCategory(pickDefaultCategory(dashboard.THEMES));
