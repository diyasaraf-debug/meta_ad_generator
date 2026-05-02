"""
Layer 2: Scrape Meta Ads Library for India-region competitor ads.

Uses Playwright (Python). Public-facing Ads Library URL:
  https://www.facebook.com/ads/library/?country=IN&q=<brand>&active_status=all

Per brand, scrolls to load N ads, then extracts:
  - ad_text (body copy)
  - hook (first line / first 60 chars)
  - format (image | video | carousel | text)
  - cta (CTA button label)
  - first_seen / last_seen timestamps
  - ad_url (snapshot URL)
  - has_video flag

Output: data/competitor_ads.json (one record per ad, brand-tagged)

USAGE:
  layer2-venv/bin/python3 2_competitors/scraper.py
  layer2-venv/bin/python3 2_competitors/scraper.py --brand "Plum Goodness" --limit 30

CAVEATS:
- Public scraping of Meta is in a gray ToS zone. Use only for internal
  competitive research, with reasonable rate limits.
- Meta's React layout changes; selectors here may need updating.
- Ads Library shows Indian ads only with country=IN.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import List, Dict
from urllib.parse import quote_plus

sys.path.insert(0, str(Path(__file__).parent.parent))
from common.tracing import log_event, new_trace_id, timed  # noqa: E402

OUT_PATH = Path(__file__).parent.parent / "data" / "competitor_ads.json"

ADS_PER_BRAND_DEFAULT = 30
SCROLL_PAUSE = (1.2, 2.4)         # randomized seconds between scrolls
PER_PAGE_TIMEOUT_MS = 45_000
INTER_BRAND_PAUSE = (3.0, 6.0)


def build_url(brand: str) -> str:
    return (
        "https://www.facebook.com/ads/library/?"
        f"active_status=all&ad_type=all&country=IN"
        f"&q={quote_plus(brand)}&search_type=keyword_unordered"
    )


async def scrape_one_brand(page, brand: str, limit: int, trace_id: str | None = None) -> List[Dict]:
    """Navigate to the brand's Ads Library page, scroll, return parsed ad records."""
    url = build_url(brand)
    print(f"  → {brand}: {url}")
    await page.goto(url, timeout=PER_PAGE_TIMEOUT_MS)
    await page.wait_for_timeout(3000)

    # Dismiss cookie banner — try many variants, English + Hindi
    cookie_sels = [
        'button:has-text("Allow all cookies")',
        'button:has-text("Decline optional cookies")',
        'button:has-text("Accept All")',
        '[aria-label="Allow all cookies"]',
        '[aria-label="Decline optional cookies"]',
    ]
    for sel in cookie_sels:
        try:
            await page.locator(sel).first.click(timeout=2000)
            break
        except Exception:
            continue
    await page.wait_for_timeout(2000)

    # Wait for ad cards to mount. Meta's class names are mangled, so we anchor
    # on the "Library ID" span (one per ad) and climb to the card boundary.
    try:
        await page.wait_for_selector('span:has-text("Library ID")', timeout=20_000)
    except Exception:
        print(f"  [warn] no ad cards found for {brand}")
        return []

    # Scroll until we have enough Library ID anchors or no more loaded
    last_count = 0
    stable_loops = 0
    while True:
        n = await page.locator('span:has-text("Library ID")').count()
        if n >= limit:
            break
        if n == last_count:
            stable_loops += 1
            if stable_loops >= 3:
                break
        else:
            stable_loops = 0
        last_count = n
        await page.mouse.wheel(0, 4000)
        await page.wait_for_timeout(int(random.uniform(*SCROLL_PAUSE) * 1000))

    n_cards = min(await page.locator('span:has-text("Library ID")').count(), limit)
    print(f"    loaded {n_cards} ad cards")

    # Climb each Library ID span to the card-shaped ancestor (width≥300, height≥300)
    # and dump full ad metadata via a single page.evaluate() — much faster than
    # iterating with multiple awaits.
    raw_ads = await page.evaluate("""(maxN) => {
        const spans = Array.from(document.querySelectorAll('span'))
            .filter(s => s.textContent && s.textContent.trim().startsWith('Library ID'));
        const seen = new Set();
        const out = [];
        for (const span of spans) {
            if (out.length >= maxN) break;
            let n = span;
            while (n && (n.offsetWidth < 300 || n.offsetHeight < 250)) n = n.parentElement;
            if (!n || seen.has(n)) continue;
            seen.add(n);
            const text = n.innerText || "";
            const videoEl = n.querySelector('video');
            const imageEl = n.querySelector('img[src*="scontent"]');
            const hasMultipleImg = (n.querySelectorAll('img').length > 2);
            const fmt = videoEl ? 'video' : (hasMultipleImg ? 'carousel' : 'image');
            out.push({
                inner_text: text,
                format: fmt,
                video_url: videoEl ? (videoEl.src || videoEl.getAttribute('src') || '') : '',
                video_poster: videoEl ? (videoEl.poster || '') : '',
                image_url: imageEl ? imageEl.src : '',
            });
        }
        return out;
    }""", limit)

    log_event("2_competitors", "brand_scraped", trace_id=trace_id, brand=brand,
              ads_loaded=n_cards, limit=limit)

    ads: List[Dict] = []
    today = datetime.now()
    for raw in raw_ads:
        text_blob = raw["inner_text"]
        lines = [ln.strip() for ln in text_blob.split("\n") if ln.strip()]
        library_id = None
        for ln in lines:
            if ln.startswith("Library ID"):
                library_id = ln.replace("Library ID:", "").replace("Library ID", "").strip()
                break

        # Parse "Started running on 12 Mar 2026" (DD Mon YYYY) or "Mar 12, 2026" (Mon DD, YYYY)
        started_running = None
        days_running = None
        for ln in lines:
            if "Started running on" not in ln:
                continue
            after = ln.split("Started running on", 1)[1].strip().rstrip(".")
            for fmt in ("%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y"):
                try:
                    dt = datetime.strptime(after.replace(",", ""), fmt)
                    started_running = dt.date().isoformat()
                    days_running = (today - dt).days
                    break
                except Exception:
                    continue
            break

        meta_keywords = ("Library ID", "Started running", "Active", "Inactive",
                         "Platforms", "Categories", "See ad details",
                         "See summary details", "Sponsored", "Open Drop-down",
                         "ads use this creative", "Show more", "Translation",
                         "Show less", "View ad in", "Why am I seeing")
        body_candidates = [ln for ln in lines
                           if not any(k in ln for k in meta_keywords) and len(ln) > 30]
        body = body_candidates[0] if body_candidates else (lines[0] if lines else "")
        hook = body[:80].rstrip()
        is_active = any("Active" in ln for ln in lines[:8])

        ads.append({
            "brand": brand,
            "library_id": library_id,
            "hook": hook,
            "ad_text": body,
            "format": raw["format"],
            "active": is_active,
            "started_running": started_running,
            "days_running": days_running,
            "video_url": raw.get("video_url", ""),
            "video_poster": raw.get("video_poster", ""),
            "image_url": raw.get("image_url", ""),
            "raw_lines": lines[:30],
        })

    return ads


async def run(brands: List[str], limit_per_brand: int, headless: bool = True, trace_id: str | None = None) -> List[Dict]:
    from playwright.async_api import async_playwright

    all_ads: List[Dict] = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless)
        ctx = await browser.new_context(
            viewport={"width": 1366, "height": 900},
            locale="en-US",
            extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/130.0.0.0 Safari/537.36"
            ),
        )
        page = await ctx.new_page()

        for i, brand in enumerate(brands):
            try:
                ads = await scrape_one_brand(page, brand, limit_per_brand, trace_id=trace_id)
                all_ads.extend(ads)
                OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
                OUT_PATH.write_text(json.dumps(all_ads, indent=2, ensure_ascii=False))
                print(f"    saved {len(all_ads)} total ads → {OUT_PATH}")
            except Exception as e:
                print(f"  [error] {brand}: {e}")
                log_event("2_competitors", "brand_error", trace_id=trace_id, brand=brand,
                          error_type=type(e).__name__, error_msg=str(e)[:200])
            if i < len(brands) - 1:
                pause = random.uniform(*INTER_BRAND_PAUSE)
                print(f"  sleeping {pause:.1f}s ...")
                time.sleep(pause)

        await browser.close()
    return all_ads


def main():
    sys.path.insert(0, str(Path(__file__).parent))
    from competitor_brands import COMPETITOR_BRANDS

    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", help="scrape one brand only", default=None)
    ap.add_argument("--limit", type=int, default=ADS_PER_BRAND_DEFAULT)
    ap.add_argument("--headed", action="store_true", help="show browser")
    args = ap.parse_args()

    brands = [args.brand] if args.brand else COMPETITOR_BRANDS

    trace_id = new_trace_id("2_competitors")
    log_event("2_competitors", "run_start", trace_id=trace_id, n_brands=len(brands), limit=args.limit)
    print(f"[trace_id={trace_id}]")

    import asyncio
    ads = asyncio.run(run(brands, args.limit, headless=not args.headed, trace_id=trace_id))
    log_event("2_competitors", "run_complete", trace_id=trace_id, n_ads=len(ads))
    print(f"\nDone. {len(ads)} total ads scraped → {OUT_PATH}")


if __name__ == "__main__":
    main()
