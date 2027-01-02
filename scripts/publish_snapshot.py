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
import unicodedata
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

# Feed URL fragment -> (source name, category slug). Category starts from the
# feed's own section. Several feeds below are general/top-stories feeds
# (Economic Times, Livemint, Forbes, Business Insider, FT, WIRED, Ars), so
# their label is only the dominant section: recategorise() below moves the
# obvious outliers (sports/entertainment/climate/...) out of it, and only
# those. Fragments are kept section-specific where the feed URL allows it so
# a future non-business feed from the same host is not silently mislabelled.
FEED_MAP = [
    ("feeds.bloomberg.com/technology", "Bloomberg", "technology"),
    ("cnbc.com", "CNBC", "markets-finance"),
    ("economictimes.indiatimes.com/markets/", "Economic Times", "markets-finance"),
    ("economictimes.indiatimes.com", "Economic Times", "business-economy"),
    ("techcrunch.com", "TechCrunch", "technology"),
    ("wired.com", "WIRED", "technology"),
    ("feeds.arstechnica.com", "Ars Technica", "technology"),
    ("technologyreview.com", "MIT Technology Review", "technology"),
    ("feeds.bbci.co.uk/news/business", "BBC News", "business-economy"),
    ("feeds.bbci.co.uk/news/politics", "BBC News", "politics-governance"),
    ("forbes.com/business", "Forbes", "business-economy"),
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

# --- Summary cleaning -------------------------------------------------------
# RSS descriptions routinely carry photo credits, "read more" tails and
# publisher boilerplate. These patterns remove that chrome only; they are
# deliberately anchored to credit/boilerplate shapes so ordinary sentences
# mentioning e.g. a photo or a credit rating survive.
_CREDIT_LABEL_RE = re.compile(
    r"\(\s*(?:photo|image|picture|credit|source)\b[^)]*\)", re.I)
_CREDIT_LINE_RE = re.compile(
    r"\b(?:photo|image|picture)\s+credit\s*[:\-]\s*[^.;]{0,80}(?:[.;]|$)"
    r"|\b(?:photo|image|picture|credit)\s*[:\-]\s*[^.;]{0,80}(?:[.;]|$)", re.I)
# "Joan Cros/NurPhoto via Getty Images", "Robby Klein/Getty Images for IMDb;",
# "Brendan SMIALOWSKI / AFP via Getty Images", "Samyukta Lakshmi/Bloomberg via
# Getty Images", "Trae Patton/NBC/Getty Images",
# "Kristine Villarroel/Business Insider" -- a capitalised name/agency chunk
# ending in an agency credit. Name tokens exclude "." so a sentence ending
# before the credit ("...in Washington, DC. Finn Gomez/Getty Images ...")
# is never swallowed into the credit.
# Two shapes: an agency-credit ending (Getty Images & co, with or without a
# name/agency prefix), or a name/agency slash credit. A bare agency name in
# prose ("Reuters reported...") is never touched.
_AGENCY_CREDIT_RE = re.compile(
    r"(?:(?:[A-Z][\w'\-]*(?:\s+(?:[A-Z][\w'\-]*|de|van|von)){0,3}\s*/\s*)?"
    r"(?:[\w'\-]+(?:\s+[\w'\-]+){0,3}\s+via\s+|(?:[\w'\-]+/)+)?"
    r"(?:Getty Images|WireImage|NurPhoto|Anadolu Agency|picture alliance)"
    r"(?:\s+for\s+[A-Z][\w&'\-]*(?:\s+[A-Z][\w&'\-]*){0,2})?"
    r"|[A-Z][\w'\-]*(?:\s+(?:[A-Z][\w'\-]*|de|van|von)){0,3}\s*/\s*"
    r"(?:Business Insider|Reuters|Associated Press|Bloomberg|AP|AFP))"
    r"\s*;?")
_VIA_AGENCY_RE = re.compile(
    r"\bvia\s+(?:Getty Images|AP|AFP|Reuters|Bloomberg)\b\s*;?", re.I)
# One or two capitalised name tokens only, so the capitalised first word of
# the following sentence ("Courtesy of Andrea Javor After being laid
# off...") is never swallowed.
_COURTESY_CREDIT_RE = re.compile(
    r"\b(?i:photo\s+)?(?i:courtesy of)\s+"
    r"(?:(?:[A-Z][a-z][\w'\-]*|[A-Z]{2,})\s+)?(?:[A-Z][a-z][\w'\-]*|[A-Z]{2,})\s*;?")
_BOILERPLATE_TAIL_RES = [
    # Everything from these markers on is publisher chrome, not the story.
    re.compile(r"\b(?:read more|also read|continue reading|click here|"
               r"read the full (?:story|article)|full story here)\b.*$", re.I | re.S),
    re.compile(r"\bthe post\b.{0,120}?\bappeared first on\b.*$", re.I | re.S),
    re.compile(r"\bthis article (?:originally appeared|was originally published)\b.*$",
               re.I | re.S),
    re.compile(r"\b(?:additional reporting|reporting|editing|written) by\b[^.]*\.?\s*$", re.I),
    re.compile(r"\b(?:copyright|©)\b.*$", re.I | re.S),
    re.compile(r"\ball rights reserved\b.*$", re.I | re.S),
    re.compile(r"\b(?:sign up|subscribe)\b[^.]{0,80}\bnewsletter\b.*$", re.I | re.S),
    re.compile(r"\bfollow us on\b.*$", re.I | re.S),
]
_BOILERPLATE_WORDS_RE = re.compile(
    r"\b(?:advertisement|sponsored content|skip to (?:main )?content)\b\s*[:\-]?\s*", re.I)
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.I)
# Feed truncation artefacts: "[...]", "[…]", a trailing "..." / "…" / "»".
_TRUNCATION_RE = re.compile(r"\s*(?:\[\s*(?:\.\.\.|…)\s*\]|\.\.\.|…|»)+\s*$")


def clean_text(raw):
    text = raw or ""
    # Unescape before stripping tags (and repeat) so double-encoded markup
    # such as &amp;lt;p&amp;gt; and entities such as &amp;#39; / &amp;rsquo;
    # do not leak into headlines or summaries as literal text.
    for _ in range(3):
        unescaped = html.unescape(text)
        if unescaped == text:
            break
        text = unescaped
    text = TAG_RE.sub(" ", text)
    text = text.replace("\u200b", " ").replace("\ufeff", " ")
    text = WS_RE.sub(" ", text).strip()
    # Drop common feed breadcrumbs / navigation prefixes.
    text = re.sub(r"^(?:home|news|business|markets|technology)\s*[>|»]\s*", "", text, flags=re.I)
    return text


def clean_summary(raw):
    """Strip credits/boilerplate/truncation artefacts from an RSS excerpt."""
    text = clean_text(raw)
    text = _URL_RE.sub(" ", text)
    text = _CREDIT_LABEL_RE.sub(" ", text)
    # A credit in the first few words with no sentence before it is a photo
    # caption ("Humane AI Pin Joan Cros/NurPhoto via Getty Images Humane,
    # founded..."): drop the caption fragment with the credit.
    match = _AGENCY_CREDIT_RE.search(text)
    if match and len(text[:match.start()].split()) <= 6 \
            and not re.search(r"[.!?]", text[:match.start()]):
        text = text[match.end():]
    text = _AGENCY_CREDIT_RE.sub(" ", text)
    text = _VIA_AGENCY_RE.sub(" ", text)
    text = _COURTESY_CREDIT_RE.sub(" ", text)
    text = _CREDIT_LINE_RE.sub(" ", text)
    text = _BOILERPLATE_WORDS_RE.sub(" ", text)
    for pattern in _BOILERPLATE_TAIL_RES:
        text = pattern.sub("", text)
    text = _TRUNCATION_RE.sub("", text)
    text = WS_RE.sub(" ", text).strip(" ;,-–—|/")
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    # Punctuation orphaned by a removed credit: "syne., Ah" / "2026. / Actors".
    text = re.sub(r"([.!?])\s*[,;]+\s+(?=[A-Z])", r"\1 ", text)
    text = re.sub(r"(?<=[.!?])\s+[/;]\s+", " ", text)
    text = WS_RE.sub(" ", text).strip(" ;,-–—|/")
    return text


def excerpt(raw, headline, source_name, max_words=60):
    text = clean_summary(raw)
    if headline and text.lower().startswith(headline.lower()):
        text = text[len(headline):].lstrip(" :-–—|")
    words = text.split()
    if len(words) < 8:
        # Empty / credit-only / boilerplate-only excerpt: no usable summary.
        # Return "" so parse_feed drops the story instead of publishing a
        # "Headline from ..." placeholder as if it were a summary.
        return ""
    if len(words) > max_words:
        capped = " ".join(words[:max_words])
        # Prefer ending on a complete sentence inside the cap; only fall
        # back to a hard cut (marked with …) when no sentence ends late
        # enough for the excerpt to still say something.
        sentence_end = max(capped.rfind(". "), capped.rfind("! "), capped.rfind("? "))
        if sentence_end > 0 and len(capped[:sentence_end + 1].split()) >= 30:
            text = capped[:sentence_end + 1]
        else:
            text = capped.rstrip(",;:") + "…"
    return text


def canonical_url(url):
    try:
        parts = urlparse(url.strip())
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query)
                       if not k.lower().startswith(("utm_", "at_", "syn-", "mc_"))
                       and k.lower() not in ("fbclid", "gclid", "mod", "ref", "source")])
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


# --- Categorisation ---------------------------------------------------------
# Only generic feed labels are ever overridden, only on a strong headline
# signal or the publisher's own URL section, and a business/finance angle in
# the headline vetoes the headline rules (so "K-Pop stocks surge" and
# "climate finance" stay in Business & Economy). Dedicated topic feeds
# (science, health, environment, politics, crime) are never overridden.
GENERIC_CATEGORIES = {"business-economy", "technology", "markets-finance"}

_BUSINESS_ANGLE_RE = re.compile(
    r"\b(?:stocks?|shares?|markets?|revenue|profits?|earnings|investors?|"
    r"investment|ipo|valuation|funding|acquisition|merger|takeover|buyout|"
    r"sponsors?(?:hip)?|deals?|business|compan(?:y|ies)|corporate|finance|"
    r"financial|bank(?:ing)?|econom(?:y|ic)|trade|tariffs?|sales|quarterly|"
    r"billion|million|crore|lakh|rupees?|dollars?|prices?|costs?|owners?(?:hip)?|purchase|"
    r"bought|buying|industry|startups?|ceo|jobs|hiring|layoffs|ai)\b", re.I)

_HEADLINE_CATEGORY_RULES = [
    ("environment-weather", re.compile(
        r"\b(?:climate change|climate crisis|carbon emissions|global warming|"
        r"greenhouse gas|heat ?wave|cold wave|monsoon|floods?|flooding|"
        r"wildfires?|avalanche|glaciers?|air pollution|air quality|aqi|"
        r"snowfall|dense fog|cyclone|earthquake|el ni(?:ñ|n)o|drought|"
        r"rainfall alert|weather alert)\b", re.I)),
    ("sports", re.compile(
        r"\b(?:cricket|ipl|bcci|wickets?|batsm[ae]n|bowlers?|test match|"
        r"football|soccer|nfl|nba|quarterback|touchdown|tennis|grand slam|"
        r"wimbledon|olympics?|world cup|formula 1|grand prix|badminton|"
        r"kabaddi|boxing|ufc|aew|wwe|wrestling|mlb|baseball|basketball|hockey|golf|motogp|cfp|college football|semifinals?|marathon|premier league|champions league|"
        r"tournament|championship)\b", re.I)),
    ("entertainment", re.compile(
        r"\b(?:box office|bollywood|hollywood|movies?|film festival|actors?|"
        r"actress(?:es)?|celebrity|album|concert|k-?pop|singers?|rappers?|"
        r"tv show|web series|ott release|wordle|netflix|streaming|theat(?:er|re)s?|rotten tomatoes|harry potter|episode|season finale)\b", re.I)),
    ("lifestyle", re.compile(
        r"\b(?:horoscope|vrat|wishes|quotes and messages|astrology|"
        r"recipe|fashion week)\b", re.I)),
]

# Publisher URL section (first two path segments only, so slug words never
# count) -> category. This is the publisher's own labelling, so no
# business-angle veto applies. India/world/politics sections are
# deliberately not mapped: those stories are often economy stories here.
_URL_SECTION_CATEGORIES = {
    "sports": "sports",
    "entertainment": "entertainment",
    "lifestyle": "lifestyle",
    "environment": "environment-weather",
    "weather": "environment-weather",
    "science": "science",
    "health": "health",
    "education": "education-career",
    "crime": "crime-law",
}


def recategorise(category_slug, headline, url):
    """Return the final category slug for one story (conservative)."""
    if category_slug not in GENERIC_CATEGORIES:
        return category_slug
    segments = [seg for seg in urlparse(url).path.lower().split("/") if seg]
    for segment in segments[:2]:
        if segment in _URL_SECTION_CATEGORIES:
            return _URL_SECTION_CATEGORIES[segment]
    if _BUSINESS_ANGLE_RE.search(headline or ""):
        return category_slug
    for slug, pattern in _HEADLINE_CATEGORY_RULES:
        if pattern.search(headline or ""):
            return slug
    return category_slug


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
        # Prefer the longest text field: some feeds carry a stub
        # <description> beside a fuller content:encoded (and vice versa).
        description = max(
            (child_text(item, {name}) for name in
             ("description", "summary", "encoded", "content")),
            key=len, default="")
        image = item_image(item, description)
        if image and not image.startswith("https://"):
            image = None
        summary = excerpt(description, headline, source_name)
        if not summary:
            continue  # no usable excerpt: never publish a placeholder
        stamp = published.strftime("%Y-%m-%d %H:%M:%S")
        final_category = recategorise(category_slug, headline, url)
        stories.append({
            "id": story_id(url),
            "headline": headline[:300],
            "summary_60": summary,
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
            "category_name": CATEGORY_NAMES[final_category],
            "category_slug": final_category,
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


# Words that carry no story identity: grammar, reporting verbs, template
# chrome ("promo codes", "top ... deals", month names) and bare years.
# Dropping them is what stops templated-but-distinct headlines such as
# "Squarespace Promo Codes: 20% Off in January 2027" and "Whoop Promo
# Codes: 20% Off This January 2027" from looking like the same story.
_HEADLINE_STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "of", "to", "in", "on", "at",
    "for", "with", "as", "by", "from", "into", "over", "under", "after",
    "before", "amid", "among", "is", "are", "was", "were", "be", "been",
    "being", "it", "its", "this", "that", "these", "those", "will",
    "would", "can", "could", "may", "might", "has", "have", "had",
    "says", "said", "say", "report", "reports", "reported", "according",
    "live", "updates", "update", "latest", "breaking", "explained",
    "watch", "check", "know", "here", "why", "how", "what", "when",
    "promo", "coupon", "coupons", "code", "codes", "off", "deal", "deals",
    "discount", "discounts", "sale", "save", "savings", "top", "best",
    "guide", "review", "reviews", "today", "tomorrow", "yesterday",
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "sunday",
}
_HEADLINE_SYNONYMS = {
    "no": "no", "not": "no", "nothing": "no", "never": "no", "none": "no",
    "govt": "government", "auto": "car", "automobile": "car",
    "canadian": "canada", "indian": "india", "chinese": "china",
    "american": "america", "iranian": "iran", "israeli": "israel",
}


def headline_tokens(headline):
    """Normalised content-token set for near-duplicate comparison."""
    text = unicodedata.normalize("NFKD", headline or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"(?<=\w)&(?=\w)", "", text.lower())  # J&K -> jk, AT&T -> att
    tokens = set()
    for token in re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", text):
        token = _HEADLINE_SYNONYMS.get(token, token)
        if len(token) > 4 and token.endswith("ies"):
            token = token[:-3] + "y"
        elif len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
            token = token[:-1]
        if token in _HEADLINE_STOPWORDS:
            continue
        if re.fullmatch(r"(?:19|20)\d{2}", token):  # bare year: no identity
            continue
        if len(token) < 2 and not token.isdigit():
            continue
        tokens.add(token)
    return frozenset(tokens)


def headlines_similar(tokens_a, tokens_b):
    """Same story, reworded? Jaccard + overlap on normalised tokens.

    Both bars must clear, with at least 3 shared content tokens, so a
    short headline wholly contained in a longer different story and
    templated headlines sharing only chrome do not merge. Short
    headlines (<3 content tokens) only merge on an identical token set.
    """
    if not tokens_a or not tokens_b:
        return False
    if min(len(tokens_a), len(tokens_b)) < 3:
        return tokens_a == tokens_b
    shared = len(tokens_a & tokens_b)
    if shared < 3:
        return False
    jaccard = shared / len(tokens_a | tokens_b)
    overlap = shared / min(len(tokens_a), len(tokens_b))
    if jaccard >= 0.40 and overlap >= 0.75:
        return True
    # Same-event cluster: different outlets angle the same event very
    # differently ("US and Israel carry out fresh strikes against
    # Iranian commanders..." vs "US-Israel launch strikes targeting
    # Mojtaba Khamenei, key Iranian sites...") sharing only the event
    # core. 4+ shared content tokens at modest overlap is that core;
    # distinct stories on one topic (two RBI actions) share far fewer.
    return shared >= 4 and jaccard >= 0.20 and overlap >= 0.35


def _summary_quality(story):
    summary = story.get("summary_60") or ""
    if "Open the original article" in summary:
        return 0
    return min(len(summary.split()), 60)


def dedupe(stories):
    """Exact-URL, exact-headline and near-duplicate suppression.

    Input is newest-first (main() sorts before calling), so the first
    copy kept is the newest. The one exception: if the kept copy's
    excerpt is the empty-excerpt fallback (or near it) and a later copy
    of the same story has a substantially richer excerpt, the richer
    copy replaces it in place -- best source wins over a thin newest.
    Exact URLs are canonicalised in parse_feed (tracking parameters,
    fragment and trailing slash stripped) and re-checked here.
    """
    seen_urls, seen_titles, seen_ids, out, kept_tokens = set(), set(), set(), [], []
    for story in stories:
        if story["source_url"] in seen_urls:
            continue
        title_key = re.sub(r"[^a-z0-9]+", " ", story["headline"].lower()).strip()
        tokens = headline_tokens(story["headline"])
        duplicate_at = None
        if title_key in seen_titles:
            duplicate_at = next(
                (i for i, kept in enumerate(out)
                 if re.sub(r"[^a-z0-9]+", " ", kept["headline"].lower()).strip() == title_key),
                None)
        if duplicate_at is None:
            duplicate_at = next(
                (i for i, kept in enumerate(kept_tokens)
                 if headlines_similar(tokens, kept)), None)
        seen_urls.add(story["source_url"])
        seen_titles.add(title_key)
        if duplicate_at is not None:
            kept = out[duplicate_at]
            if (_summary_quality(kept) < 15
                    and _summary_quality(story) >= _summary_quality(kept) + 15):
                seen_ids.discard(kept["id"])
                while story["id"] in seen_ids:
                    story["id"] += 1
                seen_ids.add(story["id"])
                out[duplicate_at] = story
                kept_tokens[duplicate_at] = tokens
            continue
        while story["id"] in seen_ids:
            story["id"] += 1
        seen_ids.add(story["id"])
        out.append(story)
        kept_tokens.append(tokens)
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
