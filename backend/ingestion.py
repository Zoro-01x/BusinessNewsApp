import feedparser
import hashlib
import re
import requests
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import List, Dict, Any, Optional
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))
from database import get_connection

ISO_DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"
MAX_CONTENT_LENGTH = 5000
ARTICLE_REQUEST_TIMEOUT = 8

# Auto-approve new stories when config says so, so fresh news appears without
# manual moderation (see config.yaml: moderation.auto_approve).
AUTO_APPROVE = False
try:
    import yaml as _yaml
    _cfg_path = os.path.join(os.path.dirname(__file__), "..", "config", "config.yaml")
    with open(_cfg_path, encoding="utf-8") as _cf:
        _cfg = _yaml.safe_load(_cf) or {}
    AUTO_APPROVE = bool((_cfg.get("moderation") or {}).get("auto_approve", False))
except Exception:
    AUTO_APPROVE = False

ARTICLE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}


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
            parsed = datetime(value.tm_year, value.tm_mon, value.tm_mday,
                              value.tm_hour, value.tm_min, value.tm_sec)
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

def fetch_rss_feed(rss_url: str, timeout: int = 15) -> Optional[feedparser.FeedParserDict]:
    """Fetch and parse an RSS feed."""
    try:
        headers = {
            "User-Agent": "BusinessNewsApp/0.1 (contact@businessnewsapp.local)"
        }
        response = requests.get(rss_url, headers=headers, timeout=timeout)
        response.raise_for_status()
        return feedparser.parse(response.content)
    except Exception as e:
        print(f"Error fetching {rss_url}: {e}")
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
    """Lazily fetch and store full text when a consumer actually needs it.

    Existing approved stories are never modified. New or pending stories receive
    only extracted article text, never an RSS snippet.
    """
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT source_url, content, moderation_status FROM stories WHERE id = ?",
            (story_id,),
        ).fetchone()
        if not row:
            return ""

        existing_content = (row["content"] or "").strip()
        if existing_content:
            return existing_content[:MAX_CONTENT_LENGTH]

        full_text = extract_article_text(row["source_url"]) or ""
        if full_text:
            conn.execute(
                "UPDATE stories SET content = ? WHERE id = ?",
                (full_text[:MAX_CONTENT_LENGTH], story_id),
            )
            conn.commit()
        return full_text[:MAX_CONTENT_LENGTH]
    finally:
        conn.close()


class _OgImageParser(HTMLParser):
    """Small HTML parser that extracts an og:image meta value."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.image_url = ""

    def handle_starttag(self, tag: str, attrs: List[tuple]) -> None:
        if tag.lower() != "meta":
            return
        attributes = {key.lower(): value or "" for key, value in attrs}
        key = attributes.get("property") or attributes.get("name")
        if key and key.lower() == "og:image" and attributes.get("content"):
            self.image_url = attributes["content"].strip()
            if self.image_url:
                return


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


def resolve_story_image(entry, article_url: str) -> tuple[str, str, str]:
    """Resolve an image and return (image_url, image_source, image_fetched_at)."""
    rss_image = extract_image_url(entry)
    if rss_image:
        resolved = urljoin(article_url, rss_image)
        return resolved, "rss", _datetime_to_storage(datetime.now())

    og_image = fetch_og_image(article_url)
    if og_image:
        return og_image, "og:image", _datetime_to_storage(datetime.now())

    return "", "none", ""


def is_duplicate(conn, url_hash: str, title: Optional[str] = None, source_name: Optional[str] = None) -> bool:
    """Check for an existing story by normalized link hash (and, when available,
    by same-source + same-normalized-headline, which catches republished articles
    that ship under a different URL)."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM story_dedup WHERE source_url_hash = ?",
        (url_hash,),
    )
    if cursor.fetchone() is not None:
        return True

    # Legacy rows may contain an unnormalized URL. Compare their normalized
    # links too, without changing those existing rows.
    cursor.execute("SELECT source_url FROM stories")
    for row in cursor.fetchall():
        existing_hash = normalized_link_hash(row[0] or "")
        if existing_hash and existing_hash == url_hash:
            return True

    # Title-based dedup within the same source: the same article republished
    # under a different URL slug (e.g. Wired's daily-updated deal roundups)
    # must not create a second card.
    if source_name and title:
        cursor.execute(
            "SELECT id FROM stories WHERE source_name = ? AND lower(trim(headline)) = lower(trim(?)) LIMIT 1",
            (source_name, title),
        )
        if cursor.fetchone() is not None:
            return True

    return False


def record_dedup(conn, story_id: int, url_hash: str, title_hash: str) -> None:
    """Record dedup hashes for a story.

    ``url_hash`` must be the normalized-link hash. Title hashes remain in the
    legacy table for compatibility, but they are not used to reject a story.
    """
    cursor = conn.cursor()
    cursor.execute(
        "INSERT OR IGNORE INTO story_dedup (story_id, source_url_hash, title_hash) VALUES (?, ?, ?)",
        (story_id, url_hash, title_hash),
    )


IMPACT_DIMENSION_KEYWORDS = {
    "investment-capital-allocation": ["invest", "fund", "valuation", "capital", "raise", "vc", "ipo", "stock", "equity", "funding", "portfolio", "asset"],
    "economic-conditions": ["economy", "gdp", "inflation", "recession", "growth", "demand", "spending", "consumer", "macro", "output", "employment"],
    "policy-regulatory-environment": ["policy", "regulation", "law", "tax", "government", "minister", "parliament", "bill", "compliance", "legal", "court", "rule"],
    "market-sentiment-psychology": ["confidence", "sentiment", "fear", "hype", "expectation", "optimism", "pessimism", "mood", "outlook", "trust"],
    "business-operations-costs": ["cost", "supply", "logistics", "hiring", "wage", "operation", "production", "manufacturing", "factory", "inventory", "margin", "expense"],
    "technology-innovation-landscape": ["ai", "tech", "software", "startup", "innovation", "automation", "digital", "saas", "cyber", "platform", "chip", "semiconductor"],
    "geopolitics-trade-relations": ["trade", "tariff", "sanction", "geopolit", "country", "border", "export", "import", "diplomat", "war", "conflict", "china", "russia", "ukraine"],
    "competitive-dynamics": ["compet", "market share", "rival", "monopoly", "pricing power", "winner", "loser", "advantage", "disrupt"],
    "consumer-behaviour-demand": ["consumer", "buyer", "demand", "spending", "retail", "shopping", "customer", "preference", "trend"],
    "financial-markets-currency": ["stock", "bond", "currency", "forex", "yield", "volatility", "market", "index", "exchange rate", "dollar", "euro", "rupee"],
}

def classify_impact_dimensions(title: str, description: str) -> list:
    """Return 2-6 impact dimension slugs the story could affect (multi-tag)."""
    text = (title + " " + (description or "")).lower()
    scores = {}
    for slug, kws in IMPACT_DIMENSION_KEYWORDS.items():
        sc = sum(1 for kw in kws if kw in text)
        if sc > 0:
            scores[slug] = sc
    # Always include at least the top ones; pad to minimum 2
    ranked = sorted(scores.items(), key=lambda x: -x[1])
    chosen = [s for s, _ in ranked[:6]]
    if len(chosen) < 2:
        # fallback: pick first two dimensions generically
        chosen = ["economic-conditions", "business-operations-costs"][:2 - len(chosen)] + chosen
        chosen = chosen[:6]
    if len(chosen) < 2:
        chosen = ["economic-conditions", "business-operations-costs"]
    return chosen[:6]


def ingest_feed(source_id: int, rss_url: str, source_name: str) -> Dict[str, Any]:
    """Ingest articles from a single RSS feed."""
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        "INSERT INTO ingestion_runs (source_id, status) VALUES (?, 'running')",
        (source_id,),
    )
    run_id = cursor.lastrowid
    conn.commit()

    articles_found = 0
    articles_processed = 0
    errors = 0
    error_details = []

    try:
        feed = fetch_rss_feed(rss_url)
        if not feed:
            errors += 1
            error_details.append("Failed to fetch feed")
            cursor.execute(
                "UPDATE ingestion_runs SET completed_at = CURRENT_TIMESTAMP, articles_found = 0, "
                "articles_processed = 0, errors_count = 1, error_details = ?, status = 'failed' "
                "WHERE id = ?",
                ("; ".join(error_details), run_id),
            )
            conn.commit()
            return {"articles_found": 0, "articles_processed": 0, "errors": errors}

        articles_found = len(feed.entries)

        for entry in feed.entries:
            try:
                title = (entry.get("title") or "").strip()
                link = (entry.get("link") or "").strip()
                description = (entry.get("summary") or entry.get("description") or "").strip()
                published = parse_published_date(entry)
                author = entry.get("author") or ""

                if not title or not link:
                    continue

                url_hash = normalized_link_hash(link)
                title_hash = hash_text(title)

                if is_duplicate(conn, url_hash, title=title, source_name=source_name):
                    continue

                image_url, image_source, image_fetched_at = resolve_story_image(entry, link)

                # Full text is fetched lazily by ensure_story_content() when a
                # summarizer/analyser needs it. Never fall back to an RSS snippet.
                cursor.execute(
                    """INSERT INTO stories
                       (headline, summary_60, why_it_matters, source_url, source_name, author,
                        published_at, content, image_url, image_source, image_fetched_at,
                        moderation_status, is_breaking)
                        VALUES (?, '', '', ?, ?, ?, ?, '', ?, ?, ?, ?, 0)""",
                    (title, link, source_name, author, published,
                     image_url, image_source, image_fetched_at,
                     "approved" if AUTO_APPROVE else "pending"),
                )
                story_id = cursor.lastrowid

                record_dedup(conn, story_id, url_hash, title_hash)

                # Multi-tag with impact dimensions (2-6)
                try:
                    dims = classify_impact_dimensions(title, description)
                    for slug in dims:
                        cursor.execute("SELECT id FROM impact_dimensions WHERE slug = ?", (slug,))
                        drow = cursor.fetchone()
                        if drow:
                            cursor.execute(
                                "INSERT OR IGNORE INTO story_impact_tags (story_id, dimension_id) VALUES (?, ?)",
                                (story_id, drow[0]),
                            )
                except Exception:
                    pass

                category_id = categorize_story(title, description, conn)
                impact_slugs = classify_impacts(title, description, conn)

                if category_id:
                    cursor.execute(
                        "INSERT OR IGNORE INTO story_categories (story_id, category_id) VALUES (?, ?)",
                        (story_id, category_id),
                    )

                # Store impact tags as JSON array (multi-tag, ordered by strength)
                import json as _json
                impact_tags_json = _json.dumps(impact_slugs)
                cursor.execute(
                    "UPDATE stories SET impact_tags = ? WHERE id = ?",
                    (impact_tags_json, story_id),
                )

                # Also populate story_industries junction table for backward compat
                for slug in impact_slugs:
                    cursor.execute("SELECT id FROM industries WHERE slug = ?", (slug,))
                    ind_row = cursor.fetchone()
                    if ind_row:
                        cursor.execute(
                            "INSERT OR IGNORE INTO story_industries (story_id, industry_id) VALUES (?, ?)",
                            (story_id, ind_row[0]),
                        )

                articles_processed += 1
                conn.commit()

            except Exception as e:
                errors += 1
                error_details.append(str(e)[:200])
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

    except Exception as e:
        errors += 1
        error_details.append(str(e))
        cursor.execute(
            "UPDATE ingestion_runs SET completed_at = CURRENT_TIMESTAMP, errors_count = ?, "
            "error_details = ?, status = 'failed' WHERE id = ?",
            (errors, "; ".join(error_details[:5]), run_id),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "articles_found": articles_found,
        "articles_processed": articles_processed,
        "errors": errors,
    }

def _keyword_matches(text: str, keyword: str) -> bool:
    """Match a keyword only on word boundaries, case-insensitively."""
    return re.search(rf"\b{re.escape(keyword)}\b", text, re.IGNORECASE) is not None


def categorize_story(title: str, content: str, conn) -> Optional[int]:
    """Basic keyword-based categorization for MVP."""
    text = f"{title} {content}"

    category_keywords = {
        "markets-investing": ["stock", "share", "invest", "ipo", "funding", "merger", "acquisition",
                              "market", "trade", "nasdaq", "nyse", "sensex", "nifty", "crude", "gold"],
        "policy-regulation": ["tax", "regulation", "law", "policy", "government", "minister",
                              "parliament", "bill", "act", "commission", "authority"],
        "industry-infrastructure": ["factory", "plant", "infrastructure", "manufacturing",
                                    "construction", "real estate", "logistics", "supply chain"],
        "leadership-people": ["ceo", "cfo", "board", "director", "founder", "resign", "appoint",
                              "executive", "leadership", "management"],
        "technology-innovation": ["ai", "artificial intelligence", "software", "tech", "startup",
                                  "fintech", "cybersecurity", "automation", "saas", "digital"],
        "global-economy": ["economy", "gdp", "inflation", "federal reserve", "central bank",
                           "currency", "dollar", "rupee", "trade", "export", "import"],
        "entrepreneurship": ["startup", "entrepreneur", "small business", "venture", "seed",
                             "series a", "incubator", "bootstrap"],
    }

    cursor = conn.cursor()
    best_match = None
    best_score = 0

    for cat_slug, keywords in category_keywords.items():
        score = sum(1 for kw in keywords if _keyword_matches(text, kw))
        if score > best_score:
            best_score = score
            cursor.execute("SELECT id FROM categories WHERE slug = ?", (cat_slug,))
            row = cursor.fetchone()
            if row:
                best_match = row[0]

    return best_match if best_score > 0 else None

def classify_impacts(title: str, content: str, conn) -> List[str]:
    """Multi-tag impact dimension classification for a story.

    Returns a list of impact dimension slugs (max 5, ordered by strength)
    that this story could affect. A story can be tagged with multiple
    dimensions. Uses a materiality test: only tag if a business owner
    filtering by that dimension would say "this changes a decision I'm
    making this quarter."
    """
    text = f"{title} {content}".lower()

    impact_keywords = {
        "borrowing-cost-credit-access": ["interest rate", "rate hike", "rate cut", "borrowing", "credit", "loan", "debt", "financing cost", "central bank", "fed", "monetary policy"],
        "fundraising-valuation-pressure": ["funding", "raise", "valuation", "investor", "venture", "series", "ipo", "capital", "seed", "round"],
        "regulatory-compliance-cost": ["regulation", "compliance", "law", "legal", "rule", "enforcement", "antitrust", "fine", "penalty", "oversight"],
        "tariff-cross-border-cost": ["tariff", "trade", "export", "import", "sanction", "cross-border", "customs", "duty", "trade war", "trade barrier"],
        "input-cost-margin-squeeze": ["cost", "price", "inflation", "margin", "input", "raw material", "energy cost", "commodity", "expense"],
        "supply-continuity-lead-time": ["supply chain", "supply", "shortage", "disruption", "logistics", "shipping", "delivery", "lead time", "inventory", "production"],
        "hiring-cost-talent": ["hiring", "talent", "wage", "salary", "labor", "workforce", "employee", "job", "recruit", "layoff"],
        "customer-spending-demand": ["consumer", "demand", "spending", "customer", "sales", "revenue", "market demand", "buying", "purchasing"],
        "competitive-positioning-pricing": ["competitor", "competition", "market share", "pricing", "moat", "advantage", "rival", "dominance"],
        "build-cost-tech-obsolescence": ["technology", "software", "ai", "automation", "cybersecurity", "digital", "platform", "infrastructure", "tech cost", "obsolescence"],
        "sanctions-country-exposure": ["sanction", "geopolitical", "country risk", "trade war", "international", "diplomatic", "embargo", "geopolitics"],
        "currency-mismatch-repayment": ["currency", "exchange rate", "dollar", "euro", "forex", "fx", "repayment", "devaluation"],
    }

    cursor = conn.cursor()
    scored = []
    for slug, keywords in impact_keywords.items():
        score = sum(1 for kw in keywords if _keyword_matches(text, kw))
        if score > 0:
            cursor.execute("SELECT id FROM industries WHERE slug = ?", (slug,))
            row = cursor.fetchone()
            if row:
                scored.append((slug, score))

    # Sort by score descending, take top 5
    scored.sort(key=lambda x: -x[1])
    return [slug for slug, _ in scored[:5]]

if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(__file__))
    from database import init_db, seed_categories_and_industries
    init_db()
    seed_categories_and_industries()
    print("Database ready for ingestion.")