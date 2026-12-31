"""Backfill image_url for existing stories.
Pass A: images from RSS feeds (media tags / content <img>).
Pass B: og:image from article pages for whatever is left.
"""
import re
import sys
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin

import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))
from database import get_connection
from ingestion import extract_image_url

OG_RE = re.compile(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', re.I)
OG_RE2 = re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', re.I)
TW_RE = re.compile(r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']', re.I)

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
HEADERS = {"User-Agent": BROWSER_UA}

JUNK_IMG_MARKERS = ("sprite", "logo", "avatar", "icon", "pixel", "tracking", "placeholder")


def upgrade_image_https(url: str) -> str:
    if url and url.lower().startswith("http://"):
        return "https://" + url[7:]
    return url


def is_good_image(url: str) -> bool:
    if not url or not url.startswith(("http://", "https://")):
        return False
    low = url.lower().split("?")[0]
    if not low.endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
        # CDN image URLs often have no extension (e.g. image.cnbcfm.com/api/v1/image/...)
        if "image" not in low and "media" not in low and "cdn" not in low:
            return False
    return True


def fetch_feed_images() -> dict:
    """Pass A: parse each enabled source feed, map article URL -> image URL."""
    import feedparser
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT rss_url FROM sources WHERE enabled = 1")
    feeds = [r[0] for r in cur.fetchall()]
    conn.close()

    mapping = {}
    for rss in feeds:
        try:
            resp = requests.get(rss, headers={"User-Agent": "BusinessNewsApp/0.1"}, timeout=15)
            feed = feedparser.parse(resp.content)
            for e in feed.entries:
                link = e.get("link", "")
                img = extract_image_url(e)
                if link and img and is_good_image(img):
                    mapping[link] = img
        except Exception:
            pass
    return mapping


def fetch_og_image(url: str):
    """Pass B: fetch article page, return og:image (absolute)."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=12, allow_redirects=True)
        if resp.status_code != 200:
            return None
        m = OG_RE.search(resp.text) or OG_RE2.search(resp.text) or TW_RE.search(resp.text)
        if m:
            img = urljoin(url, m.group(1).strip())
            if is_good_image(img):
                return img
    except Exception:
        return None
    return None


def main():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, source_url FROM stories WHERE image_url IS NULL OR image_url = ''")
    rows = cur.fetchall()
    total = len(rows)
    print(f"stories missing images: {total}")

    # Pass A: RSS feed images
    feed_map = fetch_feed_images()
    print(f"feed image map: {len(feed_map)} entries")
    updated = 0
    remaining = []
    for sid, url in rows:
        img = feed_map.get(url)
        if img:
            cur.execute("UPDATE stories SET image_url = ? WHERE id = ?", (upgrade_image_https(img), sid))
            updated += 1
        else:
            remaining.append((sid, url))
    conn.commit()
    print(f"pass A updated: {updated}, remaining: {len(remaining)}")

    # Pass B: og:image from article pages (parallel)
    og_updated = 0
    failures = 0
    if remaining:
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {pool.submit(fetch_og_image, url): (sid, url) for sid, url in remaining}
            done = 0
            for fut in as_completed(futures):
                sid, url = futures[fut]
                img = fut.result()
                done += 1
                if img:
                    cur.execute("UPDATE stories SET image_url = ? WHERE id = ?", (upgrade_image_https(img), sid))
                    og_updated += 1
                else:
                    failures += 1
                if done % 25 == 0:
                    conn.commit()
                    print(f"  progress {done}/{len(remaining)} (og found: {og_updated})")
        conn.commit()

    cur.execute("SELECT COUNT(*) FROM stories WHERE image_url IS NOT NULL AND image_url != ''")
    with_img = cur.fetchone()[0]
    conn.close()

    summary = (f"total stories missing images: {total}\n"
               f"pass A (feeds): {updated}\n"
               f"pass B (og:image): {og_updated}\n"
               f"pass B failures (keep gradient fallback): {failures}\n"
               f"stories now with images: {with_img}\n")
    with open("backfill_log.txt", "w", encoding="utf-8") as f:
        f.write(summary)
    print(summary)


if __name__ == "__main__":
    main()
