"""RSS feed ingestion, deduplication, image resolution, and categorization."""

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
from html import unescape
from html.parser import HTMLParser
import json
import logging
import os
import re
import sys
from typing import Any, Dict, List, Optional, Set
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import feedparser
import requests

sys.path.insert(0, os.path.dirname(__file__))

from config import get_section
from database import db_connection, get_connection
from rss_taxonomy import TAXONOMY_VERSION, classify_rss
from summarization import get_configured_summarizer, validate_summary_word_count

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


def extract_publisher_text(entry: Any) -> str:
    """Collect all meaningful text already supplied in an RSS/Atom entry.

    Feedparser exposes content:encoded as entry.content and common publisher
    excerpts as summary/description. Keep the original wording, strip markup,
    and de-duplicate repeated fields before summarisation.
    """
    candidates = []
    for item in entry.get("content") or []:
        if isinstance(item, dict):
            candidates.append(item.get("value") or "")
    for key in ("summary", "description", "subtitle"):
        candidates.append(entry.get(key) or "")
    for key in ("summary_detail", "description_detail"):
        detail = entry.get(key) or {}
        if isinstance(detail, dict):
            candidates.append(detail.get("value") or "")

    pieces = []
    seen = set()
    for raw in candidates:
        value = str(raw or "")
        if not value.strip():
            continue
        value = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1>", " ", value)
        value = re.sub(r"(?s)<[^>]+>", " ", value)
        value = unescape(value)
        value = re.sub(r"\s+", " ", value).strip()
        key = value.casefold()
        if value and key not in seen:
            seen.add(key)
            pieces.append(value)
    return "\n\n".join(pieces)[:MAX_CONTENT_LENGTH]


class _ArticleTextParser(HTMLParser):
    """Small dependency-free fallback for article pages without Trafilatura."""

    SKIP_TAGS = {"script", "style", "nav", "header", "footer", "aside", "form", "noscript"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.in_paragraph = False
        self.current = []
        self.paragraphs = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in self.SKIP_TAGS:
            self.skip_depth += 1
        elif not self.skip_depth and tag == "p":
            self.in_paragraph = True
            self.current = []

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in self.SKIP_TAGS and self.skip_depth:
            self.skip_depth -= 1
        elif not self.skip_depth and tag == "p" and self.in_paragraph:
            paragraph = re.sub(r"\\s+", " ", " ".join(self.current)).strip()
            if len(paragraph) >= 30:
                self.paragraphs.append(paragraph)
            self.in_paragraph = False
            self.current = []

    def handle_data(self, data):
        if not self.skip_depth and self.in_paragraph and data.strip():
            self.current.append(data.strip())


def extract_article_text(url: str) -> Optional[str]:
    """Extract article text, preferring Trafilatura with a pure-Python fallback."""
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
        try:
            from trafilatura import extract

            extracted = extract(response.text, url=response.url or url)
        except ImportError:
            parser = _ArticleTextParser()
            parser.feed(response.text)
            extracted = "\\n\\n".join(parser.paragraphs)
        if extracted and extracted.strip():
            return extracted.strip()[:MAX_CONTENT_LENGTH]
    except Exception as exc:
        _logger.debug("Article extraction failed for %s: %s", url, exc)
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


class _OgImageParser(HTMLParser):
    """Small HTML parser that extracts the first og:image meta value."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.image_url = ""

    def handle_starttag(self, tag: str, attrs: List[tuple]) -> None:
        if self.image_url or tag.lower() != "meta":
            return
        attributes = {key.lower(): value or "" for key, value in attrs}
        key = attributes.get("property") or attributes.get("name")
        if key and key.lower() == "og:image" and attributes.get("content"):
            self.image_url = attributes["content"].strip()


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
        parser = _OgImageParser()
        parser.feed(response.text)
        if not parser.image_url:
            return None
        absolute_url = urljoin(response.url or url, parser.image_url)
        if absolute_url.startswith(("http://", "https://")):
            return absolute_url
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


def resolve_story_image(entry, article_url: str, fetch_fallback: bool = True) -> tuple[str, str, str]:
    """Resolve an image and return (image_url, image_source, image_fetched_at)."""
    rss_image = extract_image_url(entry)
    if rss_image:
        resolved = urljoin(article_url, rss_image)
        return resolved, "rss", _datetime_to_storage(datetime.now())

    og_image = fetch_og_image(article_url) if fetch_fallback else None
    if og_image:
        return og_image, "og:image", _datetime_to_storage(datetime.now())

    return "", "none", ""


def _known_normalized_hashes(conn) -> Set[str]:
    rows = conn.execute("SELECT source_url FROM stories").fetchall()
    return {normalized_link_hash(row[0] or "") for row in rows if row[0]}


def is_duplicate(
    conn,
    url_hash: str,
    title: Optional[str] = None,
    source_name: Optional[str] = None,
    _cached_hashes: Optional[Set[str]] = None,
) -> bool:
    """Check for an existing story by normalized link hash or same-source headline."""
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM story_dedup WHERE source_url_hash = ?", (url_hash,))
    if cursor.fetchone() is not None:
        return True

    if _cached_hashes is not None:
        if url_hash in _cached_hashes:
            return True
    else:
        for row in cursor.execute("SELECT source_url FROM stories").fetchall():
            existing_hash = normalized_link_hash(row[0] or "")
            if existing_hash and existing_hash == url_hash:
                return True

    if source_name and title:
        cursor.execute(
            "SELECT id FROM stories WHERE source_name = ? AND lower(trim(headline)) = lower(trim(?)) LIMIT 1",
            (source_name, title),
        )
        if cursor.fetchone() is not None:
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
        "SELECT id, source_url, source_name, author, published_at, image_url, "
        "image_source, image_fetched_at, "
        "length(COALESCE(NULLIF(content, ''), summary_60, '')) AS desc_len "
        "FROM stories WHERE lower(trim(headline)) = lower(trim(?)) AND source_name != ?",
        (title, source_name),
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


def categorize_story(title: str, content: str, conn) -> Optional[int]:
    """Keyword-based categorization using word-boundary matching."""
    text = f"{title} {content}"
    cursor = conn.cursor()
    best_match = None
    best_score = 0

    for cat_slug, keywords in CATEGORY_KEYWORDS.items():
        score = sum(1 for kw in keywords if _keyword_matches(text, kw))
        if score > best_score:
            best_score = score
            row = cursor.execute("SELECT id FROM categories WHERE slug = ?", (cat_slug,)).fetchone()
            if row:
                best_match = row[0]

    return best_match if best_score > 0 else None


def classify_impacts(title: str, content: str, conn) -> List[str]:
    """Multi-tag impact subcategory classification for a story (max 5)."""
    text = f"{title} {content}".lower()
    cursor = conn.cursor()
    scored = []
    for slug, keywords in IMPACT_SUBCATEGORY_KEYWORDS.items():
        score = sum(1 for kw in keywords if _keyword_matches(text, kw))
        if score > 0:
            if cursor.execute("SELECT id FROM industries WHERE slug = ?", (slug,)).fetchone():
                scored.append((slug, score))
    scored.sort(key=lambda x: -x[1])
    return [slug for slug, _ in scored[:5]]


def ingest_feed(source_id: int, rss_url: str, source_name: str, job_id=None, feed_data=None, feed_fetched: bool = False) -> Dict[str, Any]:
    """Ingest articles from a single RSS feed."""
    articles_found = 0
    articles_processed = 0
    errors = 0
    error_details: List[str] = []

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
            known_hashes = _known_normalized_hashes(conn)
            for entry in feed.entries:
                try:
                    title = (entry.get("title") or "").strip()
                    link = (entry.get("link") or "").strip()
                    description = extract_publisher_text(entry)
                    published = parse_published_date(entry)
                    author = entry.get("author") or ""

                    if not title or not link:
                        continue

                    url_hash = normalized_link_hash(link)
                    title_hash = hash_text(title)

                    if is_duplicate(conn, url_hash, title=title, source_name=source_name, _cached_hashes=known_hashes):
                        continue

                    if is_deal_story(title, description):
                        continue

                    # Cross-source duplicate within 30 minutes: keep the
                    # longer description, drop this copy either way.
                    dup_row = _cross_source_duplicate(conn, title, source_name, published)
                    if dup_row is not None:
                        if len(description) > (dup_row["desc_len"] or 0):
                            dup_image, dup_image_source, dup_image_at = resolve_story_image(entry, link)
                            dup_class = classify_rss(title, description)
                            cursor.execute(
                                "UPDATE stories SET source_url = ?, source_name = ?, author = ?, "
                                "published_at = ?, image_url = ?, image_source = ?, image_fetched_at = ?, "
                                "rss_category_slug = ?, rss_subcategory_slug = ?, rss_taxonomy_version = ? WHERE id = ?",
                                (
                                    link, source_name, author, published,
                                    dup_image, dup_image_source, dup_image_at,
                                    dup_class["category_slug"], dup_class["subcategory_slug"],
                                    TAXONOMY_VERSION,
                                    dup_row["id"],
                                ),
                            )
                            record_dedup(conn, dup_row["id"], url_hash, title_hash)
                            known_hashes.add(url_hash)
                            conn.commit()
                        continue

                    classification = classify_rss(title, description)
                    image_url, image_source, image_fetched_at = resolve_story_image(entry, link, fetch_fallback=False)

                    article_content = description
                    summary_text = ""
                    if summarizer is not None and article_content:
                        try:
                            summary_text = validate_summary_word_count(
                                summarizer.summarize(title, article_content, source_name),
                                max_words=summarizer.max_words,
                                headline=title,
                            )
                        except Exception as exc:
                            _logger.warning("[ingest] summary from publisher feed failed for %s: %s", link, exc)

                    # RSS feeds sometimes contain only a headline or a short teaser.
                    # In that case, fetch the publisher article and summarise its text.
                    if summarizer is not None and not summary_text:
                        extracted = extract_article_text(link) or ""
                        if extracted:
                            article_content = extracted
                            try:
                                summary_text = validate_summary_word_count(
                                    summarizer.summarize(title, article_content, source_name),
                                    max_words=summarizer.max_words,
                                    headline=title,
                                )
                            except Exception as exc:
                                _logger.warning("[ingest] article summary failed for %s: %s", link, exc)

                    # Never publish a story without a validated summary. Keep it
                    # pending so the poller can retry when publisher content becomes available.
                    story_status = "approved" if _auto_approve() and summary_text else "pending"
                    if not summary_text:
                        article_content = ""

                    cursor.execute(
                        """INSERT INTO stories
                           (headline, summary_60, why_it_matters, source_url, source_name, author,
                            published_at, content, image_url, image_source, image_fetched_at,
                            moderation_status, is_breaking, rss_category_slug, rss_subcategory_slug,
                            rss_taxonomy_version)
                           VALUES (?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?) RETURNING id""",
                        (
                            title, summary_text, link, source_name, author, published,
                            article_content, image_url, image_source, image_fetched_at, story_status,
                            classification["category_slug"], classification["subcategory_slug"],
                            TAXONOMY_VERSION,
                        ),
                    )
                    story_row = cursor.fetchone()
                    story_id = story_row[0] if story_row is not None else None
                    known_hashes.add(url_hash)
                    record_dedup(conn, story_id, url_hash, title_hash)

                    for slug in classify_impact_dimensions(title, description):
                        drow = cursor.execute(
                            "SELECT id FROM impact_dimensions WHERE slug = ?", (slug,)
                        ).fetchone()
                        if drow:
                            cursor.execute(
                                "INSERT OR IGNORE INTO story_impact_tags (story_id, dimension_id) VALUES (?, ?)",
                                (story_id, drow[0]),
                            )

                    category_id = categorize_story(title, description, conn)
                    if category_id:
                        cursor.execute(
                            "INSERT OR IGNORE INTO story_categories (story_id, category_id) VALUES (?, ?)",
                            (story_id, category_id),
                        )

                    impact_slugs = classify_impacts(title, description, conn)
                    cursor.execute(
                        "UPDATE stories SET impact_tags = ? WHERE id = ?",
                        (json.dumps(impact_slugs), story_id),
                    )
                    for slug in impact_slugs:
                        ind_row = cursor.execute(
                            "SELECT id FROM industries WHERE slug = ?", (slug,)
                        ).fetchone()
                        if ind_row:
                            cursor.execute(
                                "INSERT OR IGNORE INTO story_industries (story_id, industry_id) VALUES (?, ?)",
                                (story_id, ind_row[0]),
                            )

                    articles_processed += 1
                    conn.commit()

                except Exception as exc:
                    errors += 1
                    error_details.append(str(exc)[:200])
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

    return {
        "articles_found": articles_found,
        "articles_processed": articles_processed,
        "errors": errors,
    }


if __name__ == "__main__":
    from database import init_app_db

    init_app_db()
    print("Database ready for ingestion.")
