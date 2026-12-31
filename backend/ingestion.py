"""RSS feed ingestion, deduplication, image resolution, and categorization."""

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
from html.parser import HTMLParser
import json
import logging
import os
import re
import sys
import time
from typing import Any, Dict, List, Optional, Set
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import feedparser
import requests

sys.path.insert(0, os.path.dirname(__file__))

from config import get_section
from database import db_connection, get_connection
from rss_taxonomy import TAXONOMY_VERSION, classify_rss
from text_cleaning import strip_headline_echo, strip_publisher_navigation
from business_relevance import business_relevance_reason
from ai_taxonomy import AI_TAXONOMY_VERSION, fallback_subcategories, is_business_primary
from summarization import clean_summary_text, get_configured_summarizer, validate_summary_word_count

_logger = logging.getLogger("businessnewsapp.ingestion")

ISO_DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"
MAX_CONTENT_LENGTH = 5000
ARTICLE_REQUEST_TIMEOUT = 8

ARTICLE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}

IMPACT_DIMENSION_KEYWORDS = {
    "investment-capital-allocation": [
        "invest", "fund", "valuation", "capital", "raise", "vc", "ipo",
        "stock", "equity", "funding", "portfolio", "asset",
    ],
    "economic-conditions": [
        "economy", "gdp", "inflation", "recession", "growth", "demand",
        "spending", "consumer", "macro", "output", "employment",
    ],
    "policy-regulatory-environment": [
        "policy", "regulation", "law", "tax", "government", "minister",
        "parliament", "bill", "compliance", "legal", "court", "rule",
    ],
    "market-sentiment-psychology": [
        "confidence", "sentiment", "fear", "hype", "expectation",
        "optimism", "pessimism", "mood", "outlook", "trust",
    ],
    "business-operations-costs": [
        "cost", "supply", "logistics", "hiring", "wage", "operation",
        "production", "manufacturing", "factory", "inventory", "margin", "expense",
    ],
    "technology-innovation-landscape": [
        "ai", "tech", "software", "startup", "innovation", "automation",
        "digital", "saas", "cyber", "platform", "chip", "semiconductor",
    ],
    "geopolitics-trade-relations": [
        "trade", "tariff", "sanction", "geopolit", "country", "border",
        "export", "import", "diplomat", "war", "conflict", "china", "russia", "ukraine",
    ],
    "competitive-dynamics": [
        "compet", "market share", "rival", "monopoly", "pricing power",
        "winner", "loser", "advantage", "disrupt",
    ],
    "consumer-behaviour-demand": [
        "consumer", "buyer", "demand", "spending", "retail", "shopping",
        "customer", "preference", "trend",
    ],
    "financial-markets-currency": [
        "stock", "bond", "currency", "forex", "yield", "volatility",
        "market", "index", "exchange rate", "dollar", "euro", "rupee",
    ],
}

CATEGORY_KEYWORDS = {
    "markets-investing": [
        "stock", "share", "invest", "ipo", "funding", "merger", "acquisition",
        "market", "trade", "nasdaq", "nyse", "sensex", "nifty", "crude", "gold",
    ],
    "policy-regulation": [
        "tax", "regulation", "law", "policy", "government", "minister",
        "parliament", "bill", "act", "commission", "authority",
    ],
    "industry-infrastructure": [
        "factory", "plant", "infrastructure", "manufacturing",
        "construction", "real estate", "logistics", "supply chain",
    ],
    "leadership-people": [
        "ceo", "cfo", "board", "director", "founder", "resign", "appoint",
        "executive", "leadership", "management",
    ],
    "technology-innovation": [
        "ai", "artificial intelligence", "software", "tech", "startup",
        "fintech", "cybersecurity", "automation", "saas", "digital",
    ],
    "global-economy": [
        "economy", "gdp", "inflation", "federal reserve", "central bank",
        "currency", "dollar", "rupee", "trade", "export", "import",
    ],
    "entrepreneurship": [
        "startup", "entrepreneur", "small business", "venture", "seed",
        "series a", "incubator", "bootstrap",
    ],
}

IMPACT_SUBCATEGORY_KEYWORDS = {
    "borrowing-cost-credit-access": [
        "interest rate", "rate hike", "rate cut", "borrowing", "credit", "loan",
        "debt", "financing cost", "central bank", "fed", "monetary policy",
    ],
    "fundraising-valuation-pressure": [
        "funding", "raise", "valuation", "investor", "venture", "series",
        "ipo", "capital", "seed", "round",
    ],
    "regulatory-compliance-cost": [
        "regulation", "compliance", "law", "legal", "rule", "enforcement",
        "antitrust", "fine", "penalty", "oversight",
    ],
    "tariff-cross-border-cost": [
        "tariff", "trade", "export", "import", "sanction", "cross-border",
        "customs", "duty", "trade war", "trade barrier",
    ],
    "input-cost-margin-squeeze": [
        "cost", "price", "inflation", "margin", "input", "raw material",
        "energy cost", "commodity", "expense",
    ],
    "supply-continuity-lead-time": [
        "supply chain", "supply", "shortage", "disruption", "logistics",
        "shipping", "delivery", "lead time", "inventory", "production",
    ],
    "hiring-cost-talent": [
        "hiring", "talent", "wage", "salary", "labor", "workforce",
        "employee", "job", "recruit", "layoff",
    ],
    "customer-spending-demand": [
        "consumer", "demand", "spending", "customer", "sales", "revenue",
        "market demand", "buying", "purchasing",
    ],
    "competitive-positioning-pricing": [
        "competitor", "competition", "market share", "pricing", "moat",
        "advantage", "rival", "dominance",
    ],
    "build-cost-tech-obsolescence": [
        "technology", "software", "ai", "automation", "cybersecurity",
        "digital", "platform", "infrastructure", "tech cost", "obsolescence",
    ],
    "sanctions-country-exposure": [
        "sanction", "geopolitical", "country risk", "trade war",
        "international", "diplomatic", "embargo", "geopolitics",
    ],
    "currency-mismatch-repayment": [
        "currency", "exchange rate", "dollar", "euro", "forex",
        "fx", "repayment", "devaluation",
    ],
}


def _auto_approve() -> bool:
    return bool(get_section("moderation").get("auto_approve", False))


def hash_text(text: str) -> str:
    """Generate SHA-256 hash of text for deduplication."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _datetime_to_storage(value: datetime) -> str:
    """Convert a datetime to the app's timezone-free ISO storage format."""
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.strftime(ISO_DATETIME_FORMAT)


def _parse_date_value(value: Any) -> str:
    """Parse a feed date value; return an empty string when it is invalid."""
    if value is None:
        return ""

    parsed: Optional[datetime] = None
    if isinstance(value, datetime):
        parsed = value
    elif hasattr(value, "tm_year"):
        try:
            parsed = datetime(
                value.tm_year, value.tm_mon, value.tm_mday,
                value.tm_hour, value.tm_min, value.tm_sec,
            )
        except (TypeError, ValueError):
            return ""
    elif isinstance(value, (tuple, list)) and len(value) >= 6:
        try:
            parsed = datetime(*[int(part) for part in value[:6]])
        except (TypeError, ValueError):
            return ""

    if parsed is None and isinstance(value, str):
        candidate = value.strip()
        if not candidate:
            return ""
        try:
            parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
        except ValueError:
            try:
                parsed = parsedate_to_datetime(candidate)
            except (TypeError, ValueError, OverflowError):
                parsed = None

    if parsed is None:
        return ""
    try:
        return _datetime_to_storage(parsed)
    except (TypeError, ValueError, OverflowError):
        return ""


def parse_published_date(entry: Any) -> str:
    """Parse published/updated RSS dates as YYYY-MM-DD HH:MM:SS."""
    candidates = (
        entry.get("published_parsed"),
        entry.get("published"),
        entry.get("updated_parsed"),
        entry.get("updated"),
    )
    for candidate in candidates:
        parsed = _parse_date_value(candidate)
        if parsed:
            return parsed
    return ""


def normalize_link(link: str) -> str:
    """Normalize a link for deduplication by removing trailing slash and UTM params."""
    if not link:
        return ""
    try:
        parts = urlsplit(link.strip())
        path = parts.path.rstrip("/")
        query_items = [
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if not key.lower().startswith("utm_")
        ]
        query = urlencode(query_items, doseq=True)
        return urlunsplit((parts.scheme.lower(), parts.netloc, path, query, parts.fragment))
    except (TypeError, ValueError):
        return link.strip()


def normalized_link_hash(link: str) -> str:
    """Return the stable hash used for normalized-link deduplication."""
    return hash_text(normalize_link(link))


def fetch_rss_feed(rss_url: str, timeout: Optional[int] = None) -> Optional[feedparser.FeedParserDict]:
    """Fetch and parse an RSS feed."""
    ing_cfg = get_section("ingestion")
    req_timeout = min(8, max(3, int(timeout if timeout is not None else ing_cfg.get("request_timeout", 8))))
    user_agent = str(ing_cfg.get("user_agent") or "BusinessNewsApp/0.1 (contact@businessnewsapp.local)")
    try:
        response = requests.get(rss_url, headers={"User-Agent": user_agent}, timeout=req_timeout)
        response.raise_for_status()
        return feedparser.parse(response.content)
    except Exception as exc:
        _logger.warning("Error fetching %s: %s", rss_url, exc)
        return None


def extract_article_text(url: str) -> Optional[str]:
    """Extract readable full article text, without making ingestion depend on it."""
    if not url:
        return None
    try:
        response = requests.get(
            url,
            headers=ARTICLE_HEADERS,
            timeout=ARTICLE_REQUEST_TIMEOUT,
            allow_redirects=True,
        )
        response.raise_for_status()
        from trafilatura import extract

        extracted = extract(response.text, url=response.url or url)
        if extracted:
            return extracted.strip()[:MAX_CONTENT_LENGTH]
    except Exception:
        return None
    return None


def ensure_story_content(story_id: int) -> str:
    """Lazily fetch and store full text when a consumer needs it."""
    with db_connection() as conn:
        row = conn.execute(
            "SELECT source_url, content FROM stories WHERE id = ?",
            (story_id,),
        ).fetchone()
        if not row:
            return ""
        existing_content = (row["content"] or "").strip()
        if existing_content:
            return existing_content[:MAX_CONTENT_LENGTH]
        source_url = row["source_url"]

    full_text = extract_article_text(source_url) or ""
    if full_text:
        trimmed = full_text[:MAX_CONTENT_LENGTH]
        with db_connection() as conn:
            conn.execute("UPDATE stories SET content = ? WHERE id = ?", (trimmed, story_id))
            conn.commit()
        return trimmed
    return ""


def _jsonld_image_value(value) -> str:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, list):
        for item in value:
            found = _jsonld_image_value(item)
            if found:
                return found
    if isinstance(value, dict):
        for key in ("url", "contentUrl", "@id"):
            url = value.get(key)
            if isinstance(url, str) and url.strip():
                return url.strip()
    return ""


def _jsonld_image_from_node(node) -> str:
    if isinstance(node, dict):
        found = _jsonld_image_value(node.get("image"))
        if found:
            return found
        graph = node.get("@graph")
        if isinstance(graph, list):
            for item in graph:
                found = _jsonld_image_from_node(item)
                if found:
                    return found
        for value in node.values():
            if isinstance(value, (dict, list)):
                found = _jsonld_image_from_node(value)
                if found:
                    return found
    elif isinstance(node, list):
        for item in node:
            found = _jsonld_image_from_node(item)
            if found:
                return found
    return ""


def _extract_jsonld_image(text: str) -> str:
    try:
        data = json.loads(text)
    except Exception:
        return ""
    return _jsonld_image_from_node(data)


_LEAD_IMAGE_SKIP_TOKENS = (
    "logo", "icon", "sprite", "avatar", "placeholder", "pixel", "blank", "1x1", "tracking",
)


class _PageImageParser(HTMLParser):
    """Extract og:image, twitter:image, JSON-LD image and a clean lead image.

    Priority is applied by the caller; the parser only records the first
    plausible candidate of each kind. Lead images are restricted to the
    first <img> inside <article>/<main> that is not obviously chrome
    (logos/icons/trackers or tiny dimensioned images are skipped).
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.og_image = ""
        self.twitter_image = ""
        self.jsonld_image = ""
        self.lead_image = ""
        self._in_ld_json = False
        self._ld_chunks: List[str] = []
        self._content_depth = 0

    @property
    def image_url(self) -> str:
        return self.og_image

    def handle_starttag(self, tag: str, attrs: List[tuple]) -> None:
        tag_name = tag.lower()
        attributes = {key.lower(): value or "" for key, value in attrs}
        if tag_name == "meta":
            key = (attributes.get("property") or attributes.get("name") or "").strip().lower()
            content = attributes.get("content", "").strip()
            if not content:
                return
            if key in ("og:image", "og:image:url", "og:image:secure_url") and not self.og_image:
                self.og_image = content
            elif key == "twitter:image" and not self.twitter_image:
                self.twitter_image = content
            return
        if tag_name == "script":
            if "ld+json" in attributes.get("type", "").lower():
                self._in_ld_json = True
                self._ld_chunks = []
            return
        if tag_name in ("article", "main"):
            self._content_depth += 1
            return
        if tag_name == "img" and self._content_depth > 0 and not self.lead_image:
            src = (attributes.get("src") or attributes.get("data-src") or "").strip()
            if not src or src.startswith("data:"):
                return
            lowered = src.lower()
            if any(token in lowered for token in _LEAD_IMAGE_SKIP_TOKENS):
                return
            try:
                width = int(attributes.get("width") or 0)
                height = int(attributes.get("height") or 0)
            except ValueError:
                width = height = 0
            if (width and width < 300) or (height and height < 200):
                return
            self.lead_image = src

    def handle_endtag(self, tag: str) -> None:
        tag_name = tag.lower()
        if tag_name == "script" and self._in_ld_json:
            self._in_ld_json = False
            text = "".join(self._ld_chunks)
            self._ld_chunks = []
            if not self.jsonld_image and text.strip():
                self.jsonld_image = _extract_jsonld_image(text)
        elif tag_name in ("article", "main") and self._content_depth > 0:
            self._content_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._in_ld_json:
            self._ld_chunks.append(data)


# Backwards-compatible alias (older callers/tests referenced _OgImageParser).
_OgImageParser = _PageImageParser



def cap_image_width(url: str, max_width: int = 800) -> str:
    """Cap `w`/`width` query params at `max_width` for newly ingested images.

    RSS/OG images often ship multi-megabyte originals; the UI renders them
    at <=220px. Rewriting the CDN width parameter at ingest time keeps the
    stored URL useful for every consumer without touching other params.
    URLs without a numeric width parameter are returned unchanged.
    """
    if not url:
        return url
    try:
        parts = urlsplit(str(url))
        pairs = parse_qsl(parts.query, keep_blank_values=True)
    except Exception:
        return url
    changed = False
    capped = []
    for key, value in pairs:
        if key in ("w", "width") and value.strip().isdigit() and int(value) > max_width:
            capped.append((key, str(max_width)))
            changed = True
        else:
            capped.append((key, value))
    if not changed:
        return url
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(capped), parts.fragment))


def fetch_og_image(url: str) -> Optional[str]:
    """Fetch og:image from article HTML with one request and an 8 second timeout."""
    if not url:
        return None
    try:
        response = requests.get(
            url,
            headers=ARTICLE_HEADERS,
            timeout=ARTICLE_REQUEST_TIMEOUT,
            allow_redirects=True,
        )
        response.raise_for_status()
        parser = _PageImageParser()
        parser.feed((response.text or "")[:512000])
        if not parser.image_url:
            return None
        absolute_url = urljoin(response.url or url, parser.image_url)
        if absolute_url.startswith(("http://", "https://")):
            return cap_image_width(absolute_url)
    except Exception:
        return None
    return None


def extract_image_url(entry) -> str:
    """Extract the best image URL from an RSS entry (media tags or HTML <img>)."""
    try:
        for mc in entry.get("media_content") or []:
            url = mc.get("url", "")
            medium = mc.get("medium", "")
            if url and (medium == "image" or url.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))):
                return url
        for mt in entry.get("media_thumbnail") or []:
            if mt.get("url"):
                return mt["url"]
        for enc in entry.get("enclosures") or []:
            href = enc.get("href") or enc.get("url") or ""
            etype = enc.get("type", "")
            if href and (etype.startswith("image") or href.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))):
                return href
        html = ""
        if entry.get("content"):
            html += entry["content"][0].get("value", "") or ""
        html += (entry.get("summary") or "") + (entry.get("description") or "")
        match = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', html, re.I)
        if match:
            return match.group(1)
    except Exception:
        pass
    return ""


def _upgrade_image_https(url) -> str:
    """Upgrade http:// image URLs to https:// at ingestion (CSP-safe storage)."""
    value = str(url or "")
    return "https://" + value[7:] if value.casefold().startswith("http://") else value


def fetch_page_image(url: str) -> tuple[str, str]:
    """Fetch article HTML once and return (image_url, source) by priority:
    og:image -> twitter:image -> JSON-LD image -> clean lead <img>."""
    if not url:
        return "", ""
    try:
        response = requests.get(
            url,
            headers=ARTICLE_HEADERS,
            timeout=ARTICLE_REQUEST_TIMEOUT,
            allow_redirects=True,
        )
        response.raise_for_status()
        parser = _PageImageParser()
        parser.feed((response.text or "")[:512000])
        base = response.url or url
        for candidate, source in (
            (parser.og_image, "og:image"),
            (parser.twitter_image, "twitter:image"),
            (parser.jsonld_image, "json-ld"),
            (parser.lead_image, "lead-image"),
        ):
            if candidate:
                absolute_url = urljoin(base, candidate)
                if absolute_url.startswith(("http://", "https://")):
                    return cap_image_width(absolute_url), source
    except Exception:
        return "", ""
    return "", ""


def resolve_story_image(entry, article_url: str, fetch_fallback: bool = True) -> tuple[str, str, str]:
    """Resolve an image and return (image_url, image_source, image_fetched_at).

    Fallback order: RSS/media enclosure -> og:image -> twitter:image ->
    JSON-LD image -> clean lead <img>. Every stored URL is normalized to
    https:// (and width-capped) regardless of source.
    """
    rss_image = extract_image_url(entry)
    if rss_image:
        resolved = urljoin(article_url, rss_image)
        return cap_image_width(_upgrade_image_https(resolved)), "rss", _datetime_to_storage(datetime.now())

    if fetch_fallback:
        page_image, source = fetch_page_image(article_url)
        if page_image:
            return _upgrade_image_https(page_image), source, _datetime_to_storage(datetime.now())

    return "", "none", ""


def _known_normalized_hashes(conn, include_row_count: bool = False):
    """Compatibility shim: dedup is now indexed and candidate-scoped.

    Deliberately never scans stories. The second return value is therefore zero.
    """
    return (set(), 0) if include_row_count else set()


def is_duplicate(
    conn,
    url_hash: str,
    title: Optional[str] = None,
    source_name: Optional[str] = None,
    _cached_hashes: Optional[Set[str]] = None,
    source_url: Optional[str] = None,
) -> bool:
    """Use bounded indexed lookups only; never preload the stories table."""
    if source_url:
        row = conn.execute(
            "SELECT id FROM stories WHERE source_url = ? LIMIT 1", (source_url,)
        ).fetchone()
        if row is not None:
            return True

    row = conn.execute(
        "SELECT id FROM story_dedup WHERE source_url_hash = ? LIMIT 1", (url_hash,)
    ).fetchone()
    if row is not None:
        return True

    if _cached_hashes is not None and url_hash in _cached_hashes:
        return True

    if source_name and title:
        title_hash = hash_text(title)
        row = conn.execute(
            "SELECT s.id FROM story_dedup d "
            "JOIN stories s ON s.id = d.story_id "
            "WHERE d.title_hash = ? AND s.source_name = ? LIMIT 1",
            (title_hash, source_name),
        ).fetchone()
        if row is not None:
            return True

    return False


def _cross_source_duplicate(conn, title: str, source_name: str, published: str):
    """Same normalized title from a DIFFERENT source within 30 minutes.

    Sam's duplicate rule: keep the version with the longer description,
    drop the other. Returns the existing row or None. Rows whose
    timestamps do not parse are out of scope for the 30-minute rule.
    """
    if not title or not published:
        return None
    try:
        new_time = datetime.strptime(published, ISO_DATETIME_FORMAT)
    except (TypeError, ValueError):
        return None
    rows = conn.execute(
        "SELECT s.id, s.source_url, s.source_name, s.author, s.published_at, s.image_url, "
        "s.image_source, s.image_fetched_at, "
        "length(COALESCE(NULLIF(s.content, ''), s.summary_60, '')) AS desc_len "
        "FROM story_dedup d JOIN stories s ON s.id = d.story_id "
        "WHERE d.title_hash = ? AND s.source_name != ?",
        (hash_text(title), source_name),
    ).fetchall()
    for row in rows:
        try:
            old_time = datetime.strptime(row["published_at"] or "", ISO_DATETIME_FORMAT)
        except (TypeError, ValueError):
            continue
        if abs((new_time - old_time).total_seconds()) <= 30 * 60:
            return row
    return None


def prune_old_stories(conn, retention_days: int = 15, now: Optional[datetime] = None) -> int:
    """Delete stories older than retention_days (Sam: 15 days).

    Age is determined by published_at (falling back to created_at), parsed
    through _parse_date_value so legacy RFC-2822 stamps compare correctly.
    Stories with no parsable date are always kept. Child rows in the
    story_* link tables are removed first. Returns rows deleted.
    """
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is not None:
        current = current.astimezone(timezone.utc).replace(tzinfo=None)
    cutoff = current - timedelta(days=retention_days)
    rows = conn.execute("SELECT id, published_at, created_at FROM stories").fetchall()
    old_ids = []
    for row in rows:
        stamp = _parse_date_value(row["published_at"]) or _parse_date_value(row["created_at"])
        if not stamp:
            continue
        try:
            published_dt = datetime.strptime(stamp, ISO_DATETIME_FORMAT)
        except (TypeError, ValueError):
            continue
        if published_dt < cutoff:
            old_ids.append(row["id"])
    if not old_ids:
        return 0
    tables = {
        row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    placeholders = ",".join("?" for _ in old_ids)
    for child_table in (
        "story_impact_tags",
        "story_categories",
        "story_industries",
        "article_summaries",
        "analyses",
        "story_dedup",
    ):
        if child_table in tables:
            conn.execute(f"DELETE FROM {child_table} WHERE story_id IN ({placeholders})", old_ids)
    conn.execute(f"DELETE FROM stories WHERE id IN ({placeholders})", old_ids)
    return len(old_ids)


_DEAL_HEADLINE_PATTERNS = [
    re.compile(r"\b(?:promo|coupon|discount|voucher)\s+codes?\b", re.IGNORECASE),
    re.compile(r"\bcoupons?\b", re.IGNORECASE),
    re.compile(r"\b\d+(?:\.\d+)?\s*%\s*off\b", re.IGNORECASE),
    re.compile(r"\$\s*\d+\s*off\b", re.IGNORECASE),
    re.compile(r"\bblack friday\b", re.IGNORECASE),
]


def is_deal_story(title: str, description: str = "") -> bool:
    """True for coupon/promo/discount shopping pages (Sam: keep these out).

    Headline patterns only, so economic uses of "discount"/"deal" in the
    body of a genuine news story are unaffected.
    """
    text = title or ""
    return any(pattern.search(text) for pattern in _DEAL_HEADLINE_PATTERNS)


def record_dedup(conn, story_id: int, url_hash: str, title_hash: str) -> None:
    """Record dedup hashes for a story."""
    conn.execute(
        "INSERT OR IGNORE INTO story_dedup (story_id, source_url_hash, title_hash) VALUES (?, ?, ?)",
        (story_id, url_hash, title_hash),
    )


def classify_impact_dimensions(title: str, description: str) -> list:
    """Return 2-6 impact dimension slugs the story could affect (multi-tag)."""
    text = f"{title} {description or ''}".lower()
    scores = {}
    for slug, kws in IMPACT_DIMENSION_KEYWORDS.items():
        sc = sum(1 for kw in kws if kw in text)
        if sc > 0:
            scores[slug] = sc
    ranked = sorted(scores.items(), key=lambda x: -x[1])
    chosen = [s for s, _ in ranked[:6]]
    for fallback in ("economic-conditions", "business-operations-costs"):
        if len(chosen) >= 2:
            break
        if fallback not in chosen:
            chosen.append(fallback)
    return chosen[:6]


def _keyword_matches(text: str, keyword: str) -> bool:
    """Match a keyword only on word boundaries, case-insensitively."""
    return re.search(rf"\b{re.escape(keyword)}\b", text, re.IGNORECASE) is not None


def load_reference_data(conn) -> dict:
    """Load small, static taxonomy tables once per ingestion pass."""
    return {
        "categories": {row["slug"]: row["id"] for row in conn.execute("SELECT id, slug FROM categories").fetchall()},
        "industries": {row["slug"]: row["id"] for row in conn.execute("SELECT id, slug FROM industries").fetchall()},
        "impact_dimensions": {row["slug"]: row["id"] for row in conn.execute("SELECT id, slug FROM impact_dimensions").fetchall()},
    }


def categorize_story(title: str, content: str, conn, reference_data=None) -> Optional[int]:
    """Keyword-based categorization using word-boundary matching."""
    text = f"{title} {content}"
    cursor = conn.cursor()
    best_match = None
    best_score = 0

    for cat_slug, keywords in CATEGORY_KEYWORDS.items():
        score = sum(1 for kw in keywords if _keyword_matches(text, kw))
        if score > best_score:
            best_score = score
            if reference_data is not None:
                best_match = reference_data["categories"].get(cat_slug)
            else:
                row = cursor.execute("SELECT id FROM categories WHERE slug = ?", (cat_slug,)).fetchone()
                if row:
                    best_match = row[0]

    return best_match if best_score > 0 else None


def classify_impacts(title: str, content: str, conn, reference_data=None) -> List[str]:
    """Multi-tag impact subcategory classification for a story (max 5)."""
    text = f"{title} {content}".lower()
    cursor = conn.cursor()
    scored = []
    for slug, keywords in IMPACT_SUBCATEGORY_KEYWORDS.items():
        score = sum(1 for kw in keywords if _keyword_matches(text, kw))
        if score > 0:
            exists = (slug in reference_data["industries"]) if reference_data is not None else bool(
                cursor.execute("SELECT id FROM industries WHERE slug = ?", (slug,)).fetchone()
            )
            if exists:
                scored.append((slug, score))
    scored.sort(key=lambda x: -x[1])
    return [slug for slug, _ in scored[:5]]


class _RSSArticleText(HTMLParser):
    SKIP = {"script", "style", "nav", "header", "footer", "aside", "form", "noscript"}
    BLOCK = {"p", "article", "main", "section", "h1", "h2", "h3", "br", "li"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip_depth += 1
        elif not self.skip_depth and tag in self.BLOCK:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1
        elif not self.skip_depth and tag in self.BLOCK:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.skip_depth and data.strip():
            self.parts.append(data.strip())


def clean_rss_article_text(raw_text: str, headline: str = "") -> str:
    """Strip RSS HTML chrome and duplicated leading headlines before classification/summarization."""
    raw = str(raw_text or "")
    parser = _RSSArticleText()
    try:
        parser.feed(raw)
        parser.close()
        text = " ".join(parser.parts) if parser.parts else raw
    except Exception:
        text = re.sub(r"<[^>]+>", " ", raw)
    text = strip_publisher_navigation(text)
    text = re.sub(r"\s+", " ", text).strip()
    title = str(headline or "").strip()
    if title and len(title.split()) >= 3:
        prefix = re.compile(r"^\s*" + re.escape(title) + r"(?:\s*(?:\||[—–:])\s*|\s+)?", re.IGNORECASE)
        for _ in range(2):
            cleaned = prefix.sub("", text, count=1).strip()
            if cleaned == text:
                break
            text = cleaned
    text = strip_headline_echo(text, title)
    return re.sub(r"\s+", " ", text).strip()


def extract_entry_content(entry) -> str:
    """Prefer RSS full-content fields; fall back to description/summary."""
    def value_text(value):
        if isinstance(value, dict):
            value = value.get("value") or value.get("content") or ""
        return str(value or "").strip()

    candidates = []
    for key in ("content:encoded", "content_encoded", "encoded"):
        value = entry.get(key)
        if value:
            candidates.append(value)

    content_field = entry.get("content")
    if isinstance(content_field, (list, tuple)):
        candidates.extend(content_field)
    elif content_field:
        candidates.append(content_field)

    for candidate in candidates:
        text = value_text(candidate)
        if text:
            return text

    for key in ("description", "summary"):
        text = value_text(entry.get(key))
        if text:
            return text
    return ""


def _newest_entries(feed_entries, limit: int = 10):
    """Return at most limit entries ordered newest-first by parsed publication date."""
    return sorted(feed_entries, key=lambda entry: parse_published_date(entry) or "", reverse=True)[:max(1, int(limit))]


def _safe_entry_error(exc: Exception) -> str:
    """Return a short diagnostic with URLs, credentials, and long payloads removed."""
    message = re.sub(r"https?://\S+", "[url]", str(exc))
    message = re.sub(r"(?i)(token|api[_-]?key|authorization|password|secret)\s*[:=]\s*\S+", r"\1=[redacted]", message)
    message = re.sub(r"[A-Za-z0-9_\-]{40,}", "[redacted]", message)
    message = re.sub(r"\s+", " ", message).strip()
    return message[:120] or "No safe error message"

def ingest_feed(source_id: int, rss_url: str, source_name: str, job_id=None, feed_data=None, feed_fetched: bool = False, known_hashes: Optional[Set[str]] = None, max_entries: int = 10, metrics: Optional[Dict[str, Any]] = None, summary_budget=None, error_log_budget=None, reference_data=None) -> Dict[str, Any]:
    """Ingest at most max_entries newest entries using a run-scoped dedup cache."""
    articles_found = 0
    articles_processed = 0
    duplicates_skipped = 0
    invalid_skipped = 0
    errors = 0
    processing_errors = 0
    error_log_lines = 0
    error_details: List[str] = []
    metrics = metrics if metrics is not None else {}
    metrics.setdefault("dedup_ms", 0)
    metrics.setdefault("summary_ms", 0)
    metrics.setdefault("db_ms", 0)
    metrics.setdefault("matchmaker_ms", 0)
    metrics.setdefault("matchmaker_attempted", 0)
    metrics.setdefault("matchmaker_completed", 0)
    metrics.setdefault("matchmaker_failed", 0)
    metrics.setdefault("business_relevance_rejected", 0)
    metrics.setdefault("ai_classified", 0)
    metrics.setdefault("ai_fluff_rejected", 0)
    process_started = time.perf_counter()

    with db_connection() as conn:
        cursor = conn.cursor()
        run_row = cursor.execute(
            "INSERT INTO ingestion_runs (source_id, job_id, status) VALUES (?, ?, 'running') RETURNING id",
            (source_id, job_id),
        ).fetchone()
        run_id = run_row[0] if run_row is not None else None
        conn.commit()

        try:
            feed = feed_data if feed_fetched else fetch_rss_feed(rss_url)
            if not feed:
                errors += 1
                error_details.append("Failed to fetch feed")
                cursor.execute(
                    "UPDATE ingestion_runs SET completed_at = CURRENT_TIMESTAMP, articles_found = 0, "
                    "articles_processed = 0, errors_count = 1, error_details = ?, status = 'failed' "
                    "WHERE id = ?",
                    ("; ".join(error_details), run_id),
                )
                conn.execute("UPDATE sources SET last_fetched_at = CURRENT_TIMESTAMP, last_error = ? WHERE id = ?", ("Failed to fetch feed", source_id))
                conn.commit()
                return {"articles_found": 0, "articles_processed": 0, "errors": errors}

            articles_found = len(feed.entries)
            try:
                summarizer = get_configured_summarizer()
            except Exception:
                summarizer = None
            if known_hashes is None:
                known_hashes = set()
            entries = _newest_entries(feed.entries, max_entries)
            beyond_cap = max(0, len(feed.entries) - len(entries))
            examined = len(entries)
            # New stories stay pending until the Matchmaker has written their
            # persistent index note. Auto-approved stories are released only
            # after that step succeeds.
            publish_after_matchmaker = _auto_approve()
            moderation_status = "pending"
            if reference_data is None:
                reference_data = load_reference_data(conn)

            for entry in entries:
                try:
                    title = (entry.get("title") or "").strip()
                    link = (entry.get("link") or "").strip()
                    description = clean_rss_article_text(extract_entry_content(entry), title)
                    published = parse_published_date(entry)
                    author = entry.get("author") or ""

                    if not title or not link:
                        invalid_skipped += 1
                        continue

                    url_hash = normalized_link_hash(link)
                    title_hash = hash_text(title)

                    dedup_started = time.perf_counter()
                    duplicate = is_duplicate(conn, url_hash, title=title, source_name=source_name, _cached_hashes=known_hashes, source_url=link)
                    metrics["dedup_ms"] += int((time.perf_counter() - dedup_started) * 1000)
                    if duplicate:
                        duplicates_skipped += 1
                        continue

                    if is_deal_story(title, description):
                        invalid_skipped += 1
                        continue

                    # Cross-source duplicate within 30 minutes: keep the
                    # longer description, drop this copy either way.
                    dedup_started = time.perf_counter()
                    dup_row = _cross_source_duplicate(conn, title, source_name, published)
                    metrics["dedup_ms"] += int((time.perf_counter() - dedup_started) * 1000)
                    if dup_row is not None:
                        duplicates_skipped += 1
                        if len(description) > (dup_row["desc_len"] or 0):
                            dup_image, dup_image_source, dup_image_at = resolve_story_image(entry, link)
                            dup_class = classify_rss(title, description)
                            cursor.execute(
                                "UPDATE stories SET source_url = ?, source_name = ?, author = ?, "
                                "published_at = ?, image_url = ?, image_source = ?, image_fetched_at = ?, "
                                "rss_category_slug = ?, rss_subcategory_slug = ?, rss_taxonomy_version = ?, "
                                "subcategory_slugs = COALESCE(NULLIF(subcategory_slugs, '[]'), ?) WHERE id = ?",
                                (
                                    link, source_name, author, published,
                                    dup_image, dup_image_source, dup_image_at,
                                    dup_class["category_slug"], dup_class["subcategory_slug"],
                                    TAXONOMY_VERSION,
                                    json.dumps(fallback_subcategories(dup_class["category_slug"], dup_class.get("subcategory_slug") or "")),
                                    dup_row["id"],
                                ),
                            )
                            record_dedup(conn, dup_row["id"], url_hash, title_hash)
                            known_hashes.add(url_hash)
                            conn.commit()
                        continue

                    classification = classify_rss(title, description)
                    relevance_reason = business_relevance_reason(title, classification, description)
                    if relevance_reason:
                        invalid_skipped += 1
                        metrics["business_relevance_rejected"] += 1
                        _logger.info(
                            "[ingestion] business_relevance_rejected source=%s reason=%s headline_hash=%s",
                            source_name, relevance_reason, hash_text(title)[:12],
                        )
                        continue
                    image_url, image_source, image_fetched_at = resolve_story_image(entry, link, fetch_fallback=False)

                    summary_started = time.perf_counter()
                    summary_meta = None
                    try:
                        if summary_budget is not None:
                            summary_text, summary_meta = summary_budget.summarize(
                                title, description, source_name, link,
                                classification=classification,
                            )
                        else:
                            summary_text = (
                                validate_summary_word_count(summarizer.summarize(title, description, source_name))
                                if summarizer is not None else ""
                            )
                    except Exception:
                        summary_text = ""
                    summary_text = clean_summary_text(summary_text, author, title)
                    # Batch 3: a valid AI classification from the summarizer
                    # overrides the keyword placement in the same LLM call.
                    # Non-business primaries without business impact are
                    # rejected here as fluff (the keyword gate already ran).
                    ai_classification = None
                    if summary_meta and summary_meta.get("ai_category_slug"):
                        ai_classification = {
                            "category_slug": str(summary_meta["ai_category_slug"]),
                            "subcategory_slugs": [
                                str(s) for s in (summary_meta.get("ai_subcategory_slugs") or [])
                            ],
                            "business_impact": bool(summary_meta.get("ai_business_impact")),
                        }
                    if ai_classification is not None:
                        if not is_business_primary(ai_classification["category_slug"]) and not ai_classification["business_impact"]:
                            invalid_skipped += 1
                            metrics["ai_fluff_rejected"] += 1
                            _logger.info(
                                "[ingestion] ai_fluff_rejected source=%s primary=%s headline_hash=%s",
                                source_name, ai_classification["category_slug"], hash_text(title)[:12],
                            )
                            continue
                        metrics["ai_classified"] += 1
                        final_category = ai_classification["category_slug"]
                        final_subs = ai_classification["subcategory_slugs"]
                        final_impact = 1 if ai_classification["business_impact"] else 0
                        taxonomy_version = AI_TAXONOMY_VERSION
                    else:
                        final_category = classification["category_slug"]
                        final_subs = fallback_subcategories(
                            final_category, classification.get("subcategory_slug") or ""
                        )
                        final_impact = 0
                        taxonomy_version = TAXONOMY_VERSION
                    metrics["summary_ms"] += int((time.perf_counter() - summary_started) * 1000)
                    # No headline-as-summary fallback: an empty summary_60
                    # keeps the story eligible for the poller's later
                    # summary backfill (WHERE summary_60 IS NULL OR '').

                    cursor.execute(
                        """INSERT INTO stories
                           (headline, summary_60, why_it_matters, source_url, source_name, author,
                            published_at, content, image_url, image_source, image_fetched_at,
                            moderation_status, is_breaking, rss_category_slug, rss_subcategory_slug,
                            rss_taxonomy_version, subcategory_slugs, business_impact)
                           VALUES (?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?) RETURNING id""",
                        (
                            title, summary_text, link, source_name, author, published,
                            description, image_url, image_source, image_fetched_at, moderation_status,
                            final_category, classification["subcategory_slug"],
                            taxonomy_version, json.dumps(final_subs), final_impact,
                        ),
                    )
                    story_row = cursor.fetchone()
                    story_id = story_row[0] if story_row is not None else None
                    if summary_text and summary_meta and story_id is not None:
                        from types import SimpleNamespace
                        from summarization import upsert_story_summary
                        upsert_story_summary(
                            conn, story_id, summary_text,
                            SimpleNamespace(
                                model_name=summary_meta["model_name"],
                                model_version=summary_meta["model_version"],
                            ),
                        )
                    known_hashes.add(url_hash)
                    record_dedup(conn, story_id, url_hash, title_hash)

                    for slug in classify_impact_dimensions(title, description):
                        dimension_id = reference_data["impact_dimensions"].get(slug)
                        if dimension_id:
                            cursor.execute(
                                "INSERT OR IGNORE INTO story_impact_tags (story_id, dimension_id) VALUES (?, ?)",
                                (story_id, dimension_id),
                            )

                    category_id = None
                    if ai_classification is not None and reference_data is not None:
                        category_id = reference_data["categories"].get(final_category)
                    if not category_id:
                        category_id = categorize_story(title, description, conn, reference_data=reference_data)
                    if category_id:
                        cursor.execute(
                            "INSERT OR IGNORE INTO story_categories (story_id, category_id) VALUES (?, ?)",
                            (story_id, category_id),
                        )

                    impact_slugs = classify_impacts(title, description, conn, reference_data=reference_data)
                    cursor.execute(
                        "UPDATE stories SET impact_tags = ? WHERE id = ?",
                        (json.dumps(impact_slugs), story_id),
                    )
                    for slug in impact_slugs:
                        industry_id = reference_data["industries"].get(slug)
                        if industry_id:
                            cursor.execute(
                                "INSERT OR IGNORE INTO story_industries (story_id, industry_id) VALUES (?, ?)",
                                (story_id, industry_id),
                            )

                    articles_processed += 1
                    conn.commit()

                    # Matchmaker runs only after the story header and summary
                    # are stored. A failed call leaves the story pending and
                    # the pending index row is retried by the bounded backfill.
                    if story_id is not None:
                        match_started = time.perf_counter()
                        metrics["matchmaker_attempted"] += 1
                        try:
                            from matchmaker import match_story
                            match_result = match_story(
                                conn, story_id,
                                publish_after_matchmaker=publish_after_matchmaker,
                            )
                            if match_result.get("status") in {"complete", "already_complete"}:
                                metrics["matchmaker_completed"] += 1
                            else:
                                metrics["matchmaker_failed"] += 1
                                _logger.warning(
                                    "[ingestion] matchmaker returned non-complete status story_id=%s status=%s",
                                    story_id, match_result.get("status", "unknown"),
                                )
                        except Exception as match_exc:
                            metrics["matchmaker_failed"] += 1
                            _logger.warning(
                                "[ingestion] matchmaker deferred story_id=%s error_type=%s",
                                story_id, type(match_exc).__name__,
                            )
                        finally:
                            metrics["matchmaker_ms"] += int(
                                (time.perf_counter() - match_started) * 1000
                            )

                except Exception as exc:
                    errors += 1
                    processing_errors += 1
                    error_details.append(f"{type(exc).__name__}: {_safe_entry_error(exc)}")
                    if error_log_budget is None:
                        error_log_budget = {"logged": 0, "limit": 10}
                    if error_log_budget["logged"] < error_log_budget["limit"]:
                        safe_source = re.sub(r"[\\r\\n\\t]", " ", str(source_name))[:80]
                        _logger.warning(
                            "[ingestion] entry failed source=%s error_type=%s message=%s",
                            safe_source, type(exc).__name__, _safe_entry_error(exc),
                        )
                        error_log_lines += 1
                        error_log_budget["logged"] += 1
                    conn.rollback()

            cursor.execute(
                """UPDATE ingestion_runs
                   SET completed_at = CURRENT_TIMESTAMP, articles_found = ?,
                       articles_processed = ?, errors_count = ?, error_details = ?,
                       status = 'completed'
                   WHERE id = ?""",
                (articles_found, articles_processed, errors, "; ".join(error_details[:5]), run_id),
            )
            conn.commit()

        except Exception as exc:
            errors += 1
            error_details.append(str(exc))
            cursor.execute(
                "UPDATE ingestion_runs SET completed_at = CURRENT_TIMESTAMP, errors_count = ?, "
                "error_details = ?, status = 'failed' WHERE id = ?",
                (errors, "; ".join(error_details[:5]), run_id),
            )
            conn.commit()

    with db_connection() as status_conn:
        status_conn.execute(
            "UPDATE sources SET last_fetched_at = CURRENT_TIMESTAMP, last_error = ? WHERE id = ?",
            ("; ".join(error_details[:3])[:500] if errors else None, source_id),
        )
        status_conn.commit()

    metrics["db_ms"] += max(0, int((time.perf_counter() - process_started) * 1000) - int(metrics.get("dedup_ms", 0)) - int(metrics.get("summary_ms", 0)))
    return {
        "articles_found": articles_found,
        "articles_processed": articles_processed,
        "duplicates_skipped": duplicates_skipped,
        "invalid_skipped": invalid_skipped,
        "beyond_cap": max(0, articles_found - min(articles_found, max_entries)),
        "examined": min(articles_found, max_entries),
        "processing_errors": processing_errors,
        "errors": errors,
    }


if __name__ == "__main__":
    from database import init_app_db

    init_app_db()
    print("Database ready for ingestion.")
