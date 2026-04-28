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
  layer2-venv/bin/python3 layer2/scraper.py
  layer2-venv/bin/python3 layer2/scraper.py --brand "Plum Goodness" --limit 30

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
import sys
import time
from pathlib import Path
from typing import List, Dict
from urllib.parse import quote_plus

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


async def scrape_one_brand(page, brand: str, limit: int) -> List[Dict]:
    """Navigate to the brand's Ads Library page, scroll, return parsed ad records."""
    url = build_url(brand)
    print(f"  → {brand}: {url}")
    await page.goto(url, timeout=PER_PAGE_TIMEOUT_MS)

    # Dismiss any cookie banner that pops up
    try:
        await page.locator('button:has-text("Allow all cookies"),button:has-text("Decline optional cookies")').first.click(timeout=5000)
    except Exception:
        pass

    # Wait for ad cards to mount. Meta uses class-mangled divs — we use role/text
    # heuristics instead of brittle class names.
    try:
        await page.wait_for_selector('text=Library ID', timeout=20_000)
    except Exception:
        print(f"  [warn] no ad cards found for {brand}")
        return []

    # Scroll until we have enough cards or no more loaded
    last_count = 0
    stable_loops = 0
    while True:
        cards = await page.locator('div:has-text("Library ID")').all()
        if len(cards) >= limit:
            break
        if len(cards) == last_count:
            stable_loops += 1
            if stable_loops >= 3:
                break
        else:
            stable_loops = 0
        last_count = len(cards)
        await page.mouse.wheel(0, 4000)
        await page.wait_for_timeout(int(random.uniform(*SCROLL_PAUSE) * 1000))

    cards = await page.locator('div:has-text("Library ID")').all()
    cards = cards[:limit]
    print(f"    loaded {len(cards)} ad cards")

    # Extract text content per card. Meta's structure: each card is a div block
    # with the ad text, library ID, runtime metadata, and a media region.
    ads: List[Dict] = []
    for i, card in enumerate(cards):
        try:
            text_blob = await card.inner_text()
        except Exception:
            continue
        lines = [ln.strip() for ln in text_blob.split("\n") if ln.strip()]
        # Heuristic parse:
        library_id = next((ln.replace("Library ID:", "").strip()
                           for ln in lines if ln.startswith("Library ID")), None)
        # The body text is usually the longest non-meta line
        meta_keywords = ("Library ID", "Started running", "Active", "Inactive",
                         "Platforms", "Categories", "See ad details", "See summary details")
        body_candidates = [ln for ln in lines
                           if not any(k in ln for k in meta_keywords) and len(ln) > 30]
        body = body_candidates[0] if body_candidates else (lines[0] if lines else "")
        hook = body[:80].rstrip()

        # Format detection: presence of video / image / carousel cues
        fmt = "image"
        try:
            if await card.locator("video").count() > 0:
                fmt = "video"
            elif await card.locator('div[aria-label*="Carousel"]').count() > 0:
                fmt = "carousel"
        except Exception:
            pass

        # Active / runtime metadata
        is_active = any("Active" in ln for ln in lines[:6])

        ads.append({
            "brand": brand,
            "library_id": library_id,
            "hook": hook,
            "ad_text": body,
            "format": fmt,
            "active": is_active,
            "raw_lines": lines[:30],     # for debugging if parser misses fields
        })

    return ads


async def run(brands: List[str], limit_per_brand: int, headless: bool = True) -> List[Dict]:
    from playwright.async_api import async_playwright

    all_ads: List[Dict] = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless)
        ctx = await browser.new_context(
            viewport={"width": 1366, "height": 900},
            locale="en-IN",
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/130.0.0.0 Safari/537.36"
            ),
        )
        page = await ctx.new_page()

        for i, brand in enumerate(brands):
            try:
                ads = await scrape_one_brand(page, brand, limit_per_brand)
                all_ads.extend(ads)
                # Incremental save so a crash mid-run doesn't lose everything
                OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
                OUT_PATH.write_text(json.dumps(all_ads, indent=2, ensure_ascii=False))
                print(f"    saved {len(all_ads)} total ads → {OUT_PATH}")
            except Exception as e:
                print(f"  [error] {brand}: {e}")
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

    import asyncio
    ads = asyncio.run(run(brands, args.limit, headless=not args.headed))
    print(f"\nDone. {len(ads)} total ads scraped → {OUT_PATH}")


if __name__ == "__main__":
    main()
