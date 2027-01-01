#!/usr/bin/env python3
"""Build the public wordds snapshot from RSS feeds. Zero database access.

Public readers are served from this snapshot (see docs/snapshot-architecture.md),
so a database quota can never take the feed down. The snapshot is regenerated
hourly by .github/workflows/publish-snapshot.yml and committed back to the repo;
frontend/snapshot.json is the same payload as a static file.

Safety gate: if too few feeds succeed or too few stories are collected, this
script exits non-zero and leaves the previous snapshot untouched.
"""

import hashlib
import html
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

ROOT = Path(__file__).resolve().parent.parent
FEEDS_PATH = ROOT / "data" / "rss_feeds.txt"
JSON_OUT = ROOT / "frontend" / "snapshot.json"
JS_OUT = ROOT / "functions" / "_lib" / "snapshot-data.js"

MAX_STORIES = 300
MAX_PER_FEED = 30
MAX_AGE = timedelta(days=7)
MIN_STORIES = 20
MIN_FEEDS = 5
# Snapshot ids live far above database ids so saved database stories can
# never collide with snapshot stories.
ID_BASE = 900_000_000
ID_SPAN = 89_999_999

CATEGORY_NAMES = {
    "business-economy": "Business & Economy",
    "markets-finance": "Markets & Finance",
    "technology": "Technology",
    "india-national": "India / National",
    "world-international": "World / International",
    "politics-governance": "Politics & Governance",
    "science": "Science",
    "health": "Health",
    "education-career": "Education & Career",
    "sports": "Sports",
    "entertainment": "Entertainment",
    "lifestyle": "Lifestyle",
    "environment-weather": "Environment & Weather",
    "crime-law": "Crime & Law",
}

# Feed URL fragment -> (source name, category slug). Category comes from the
# feed's own section, never guessed per story.
FEED_MAP = [
    ("feeds.bloomberg.com", "Bloomberg", "technology"),
    ("cnbc.com", "CNBC", "markets-finance"),
    ("economictimes.indiatimes.com", "Economic Times", "business-economy"),
    ("techcrunch.com", "TechCrunch", "technology"),
    ("wired.com", "WIRED", "technology"),
    ("feeds.arstechnica.com", "Ars Technica", "technology"),
    ("technologyreview.com", "MIT Technology Review", "technology"),
    ("feeds.bbci.co.uk/news/business", "BBC News", "business-economy"),
    ("feeds.bbci.co.uk/news/politics", "BBC News", "politics-governance"),
    ("forbes.com", "Forbes", "business-economy"),
    ("moneycontrol.com", "Moneycontrol", "markets-finance"),
    ("feeds.marketwatch.com", "MarketWatch", "markets-finance"),
    ("businessinsider.com", "Business Insider", "business-economy"),
    ("feeds.a.dj.com", "WSJ", "business-economy"),
    ("ft.com", "Financial Times", "business-economy"),
    ("livemint.com", "Livemint", "business-economy"),
    ("nature.com", "Nature", "science"),
    ("sciencedaily.com", "ScienceDaily", "science"),
    ("phys.org", "Phys.org", "science"),
    ("statnews.com", "STAT", "health"),
    ("kffhealthnews.org", "KFF Health News", "health"),
    ("news.mongabay.com", "Mongabay", "environment-weather"),
    ("jurist.org", "JURIST", "crime-law"),
    ("scotusblog.com", "SCOTUSblog", "crime-law"),
]

TAG_RE = re.compile(r"<[^>]+>")
IMG_RE = re.compile(r"""<img[^>]+src=["']([^"']+)["']""", re.I)
WS_RE = re.compile(r"\s+")


def clean_text(raw):
    text = html.unescape(TAG_RE.sub(" ", raw or ""))
    text = WS_RE.sub(" ", text).strip()
    # Drop common feed breadcrumbs / navigation prefixes.
    text = re.sub(r"^(?:home|news|business|markets|technology)\s*[>|»]\s*", "", text, flags=re.I)
    return text


def excerpt(raw, headline, source_name, max_words=60):
    text = clean_text(raw)
    if headline and text.lower().startswith(headline.lower()):
        text = text[len(headline):].lstrip(" :-–—|")
    words = text.split()
    if len(words) < 8:
        return f"Headline from {source_name}. Open the original article for the full story."
    if len(words) > max_words:
        text = " ".join(words[:max_words]).rstrip(",;:") + "…"
    return text


def canonical_url(url):
    try:
        parts = urlparse(url.strip())
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query)
                       if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid")])
    return urlunparse((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/") or "/", "", query, ""))


def story_id(url):
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
    return ID_BASE + (int(digest[:8], 16) % ID_SPAN)


def parse_date(raw):
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        dt = None
    if dt is None:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def local(tag):
    return tag.rsplit("}", 1)[-1].lower()


def child_text(item, names):
    for child in item:
        if local(child.tag) in names and child.text and child.text.strip():
            return child.text.strip()
    return ""


def item_image(item, description):
    for child in item:
        name = local(child.tag)
        if name in ("content", "thumbnail") and child.get("url"):
            medium = (child.get("medium") or "").lower()
            ctype = (child.get("type") or "").lower()
            if medium in ("", "image") or ctype.startswith("image"):
                return child.get("url")
        if name == "enclosure" and (child.get("type") or "").startswith("image") and child.get("url"):
            return child.get("url")
    match = IMG_RE.search(description or "")
    return match.group(1) if match else None


def item_link(item):
    link = child_text(item, {"link"})
    if link:
        return link
    for child in item:  # Atom <link href="..."/>
        if local(child.tag) == "link" and child.get("href"):
            rel = (child.get("rel") or "alternate").lower()
            if rel in ("alternate", ""):
                return child.get("href")
    return child_text(item, {"guid", "id"})


def parse_feed(xml_bytes, source_name, category_slug, now):
    """Parse one RSS/Atom feed into snapshot story dicts (newest first)."""
    root = ET.fromstring(xml_bytes)
    items = [el for el in root.iter() if local(el.tag) in ("item", "entry")]
    stories = []
    for item in items[:MAX_PER_FEED]:
        headline = clean_text(child_text(item, {"title"}))
        url = canonical_url(item_link(item))
        published = parse_date(child_text(item, {"pubdate", "published", "updated", "date"}))
        if not headline or not url or published is None:
            continue
        if published > now + timedelta(hours=1) or published < now - MAX_AGE:
            continue
        description = child_text(item, {"description", "summary", "encoded", "content"})
        image = item_image(item, description)
        if image and not image.startswith("https://"):
            image = None
        stamp = published.strftime("%Y-%m-%d %H:%M:%S")
        stories.append({
            "id": story_id(url),
            "headline": headline[:300],
            "summary_60": excerpt(description, headline, source_name),
            "source_url": url,
            "source_name": source_name,
            "author": clean_text(child_text(item, {"author", "creator"}))[:120],
            "published_at": stamp,
            "created_at": stamp,
            "category_id": None,
            "industry_id": None,
            "tags": [],
            "impact_tags": [],
            "image_url": image,
            "is_breaking": 0,
            "moderation_status": "approved",
            "rss_category_slug": category_slug,
            "rss_subcategory_slug": "",
            "subcategory_slugs": [],
            "subcategories": [],
            "business_impact": 0,
            "category_name": CATEGORY_NAMES[category_slug],
            "category_slug": category_slug,
            "industry_name": None,
            "industry_slug": None,
        })
    return stories


def feed_identity(url):
    for fragment, source_name, category_slug in FEED_MAP:
        if fragment in url:
            return source_name, category_slug
    host = urlparse(url).netloc.lower().removeprefix("www.")
    return host, "business-economy"


def dedupe(stories):
    seen_urls, seen_titles, seen_ids, out = set(), set(), set(), []
    for story in stories:
        title_key = re.sub(r"[^a-z0-9]+", " ", story["headline"].lower()).strip()
        if story["source_url"] in seen_urls or title_key in seen_titles:
            continue
        while story["id"] in seen_ids:
            story["id"] += 1
        seen_urls.add(story["source_url"])
        seen_titles.add(title_key)
        seen_ids.add(story["id"])
        out.append(story)
    return out


def fetch(url):
    request = urllib.request.Request(url, headers={
        "User-Agent": "wordds-snapshot-publisher/1.0 (+https://wordds.pages.dev/app)",
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
    })
    with urllib.request.urlopen(request, timeout=20) as response:
        return response.read(2_000_000)


def main():
    now = datetime.now(timezone.utc)
    feed_urls = [line.strip() for line in FEEDS_PATH.read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.strip().startswith("#")]
    stories, ok_feeds, failed = [], 0, []
    for url in feed_urls:
        source_name, category_slug = feed_identity(url)
        try:
            parsed = parse_feed(fetch(url), source_name, category_slug, now)
        except Exception as error:  # one bad feed must not stop the snapshot
            failed.append(f"{url}: {error}")
            continue
        if parsed:
            ok_feeds += 1
            stories.extend(parsed)
        else:
            failed.append(f"{url}: no usable stories")
    stories.sort(key=lambda s: (s["published_at"], s["id"]), reverse=True)
    stories = dedupe(stories)[:MAX_STORIES]
    for line in failed:
        print(f"feed failed: {line}", file=sys.stderr)
    print(f"feeds ok: {ok_feeds}/{len(feed_urls)}, stories: {len(stories)}")
    if ok_feeds < MIN_FEEDS or len(stories) < MIN_STORIES:
        print("snapshot safety gate: keeping previous snapshot", file=sys.stderr)
        return 1
    generated_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    payload = {"generated_at": generated_at, "stories": stories}
    JSON_OUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
                        encoding="utf-8")
    JS_OUT.write_text(
        "// Generated by scripts/publish_snapshot.py — do not edit by hand.\n"
        f"export const SNAPSHOT_GENERATED_AT = {json.dumps(generated_at)};\n"
        f"export const SNAPSHOT_STORIES = {json.dumps(stories, ensure_ascii=False, separators=(',', ':'))};\n",
        encoding="utf-8")
    print(f"wrote {JSON_OUT} and {JS_OUT} at {generated_at}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
