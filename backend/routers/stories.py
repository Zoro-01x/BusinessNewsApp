"""Story feed, category, industry, and impact-dimension endpoints."""

from datetime import date, datetime, time, timedelta, timezone
from email.utils import parsedate_to_datetime

try:
    from zoneinfo import ZoneInfo

    IST = ZoneInfo("Asia/Kolkata")
except Exception:  # Windows without tzdata: India has no DST, fixed offset is equivalent.
    IST = timezone(timedelta(hours=5, minutes=30), name="IST")


def ist_day_start_utc(day: date) -> str:
    """Start of an IST calendar day as UTC '%Y-%m-%d %H:%M:%S' (storage format)."""
    return datetime.combine(day, time.min, tzinfo=IST).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
import json
import re
from typing import Any, List, Optional

from fastapi import APIRouter, HTTPException, Query, Response

from database import db_connection, ensure_ai_columns
from summarization import clean_summary_text, validate_summary_word_count
from rss_taxonomy import CATEGORY_NAMES, SUBCATEGORY_NAMES, TAXONOMY, UNCATEGORIZED, slugify
from business_relevance import is_business_relevant
from ai_taxonomy import ALL_SUBCATEGORY_SLUGS

router = APIRouter()


def story_sort_datetime(value: Any) -> str:
    """Return a UTC sort key for both ISO and legacy RSS dates."""
    if not value:
        return ""
    text = str(value).strip()
    parsed: Optional[datetime] = None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError, OverflowError):
            return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _default_feed_category_priority(row: Any) -> int:
    """Business-first default feed rank, using rss_taxonomy.py slugs."""
    try:
        category = str(row["rss_category_slug"] or "")
    except (KeyError, IndexError):
        category = ""
    try:
        subcategory = str(row["rss_subcategory_slug"] or "")
    except (KeyError, IndexError):
        subcategory = ""
    if subcategory == "startups":
        return 2
    return {
        "business-economy": 0,
        "markets-finance": 1,
        "technology": 2,
        "india-national": 3,
        "world-international": 4,
    }.get(category, 5)


def _rank_default_feed_rows(rows: list) -> list:
    """Rank categories first, then preserve recency within each category."""
    def recency(row):
        keys = row.keys()
        published = row["published_at"] if "published_at" in keys else None
        created = row["created_at"] if "created_at" in keys else None
        return story_sort_datetime(published) or story_sort_datetime(created)

    newest_first = sorted(
        rows,
        key=lambda row: (recency(row), int(row["id"] or 0) if "id" in row.keys() else 0),
        reverse=True,
    )
    return sorted(newest_first, key=_default_feed_category_priority)


def word_match(text: Any, word: str) -> int:
    """Return 1 if `word` appears on word boundaries in `text`, else 0."""
    if not text or not word:
        return 0
    return 1 if re.search(rf"\b{re.escape(word)}\w*", str(text), re.IGNORECASE) else 0


# SQL equivalents of the two UDFs above, so the same queries run on local
# SQLite and on Turso (whose HTTP protocol has no user-defined functions).
# Verified equivalent by backend/tests/test_story_sql_equivalence.py.

_SORT_GLOB = "*[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9]*"


def sort_key_sql(col: str) -> str:
    """UTC sort key for a date column; invalid/empty values become '' (as the UDF)."""
    return f"CASE WHEN {col} GLOB '{_SORT_GLOB}' THEN {col} ELSE '' END"


def word_match_pattern(word: str) -> str:
    """Regex emulating Python's \\b word boundaries (case-insensitive via lower())."""
    return r"(^|[^A-Za-z0-9_])" + re.escape(word.lower()) + r"[A-Za-z0-9_]*"


def word_match_sql(col: str) -> str:
    """SQL word-boundary match; consumes two params: the word, then the pattern."""
    return (
        f"CASE WHEN {col} IS NULL OR ? = '' THEN 0 "
        f"WHEN lower({col}) REGEXP ? THEN 1 ELSE 0 END"
    )


def _parse_json_list(raw: Any) -> list:
    if isinstance(raw, list):
        return raw
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


def _safe_http_url(value: Any) -> Optional[str]:
    """Only expose navigable HTTP(S) URLs from untrusted scraped records."""
    if not value:
        return None
    from urllib.parse import urlsplit

    raw = str(value).strip()
    try:
        parsed = urlsplit(raw)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return None
    except ValueError:
        return None
    return raw


def _headline_entities(headline: Any) -> set:
    """Extract simple capitalized name tokens/phrases for feed diversity."""
    stop = {"The", "This", "That", "What", "When", "After", "Before", "How", "Why",
            "New", "More", "Latest", "Breaking", "India", "Indian", "United", "States", "World"}
    matches = re.findall(r"\b[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})*", str(headline or ""))
    return {name.casefold() for name in matches if name.split()[0] not in stop}


def _diversify_feed_rows(rows: list, limit: int) -> list:
    """Diversity v1: de-cluster named headline entities and cap World in the first five.

    The endpoint accumulates SQL-ordered chunks until it holds offset+limit
    diversified rows, then slices the requested page, so pages are disjoint
    and full (diversify skips are consumed from the processed prefix, never
    re-emitted on a later page).
    """
    candidates = list(rows)
    non_world_total = sum(
        str(row["rss_category_slug"] or "") != "world-international" for row in candidates
    )
    business_markets_tech_total = sum(
        _default_feed_category_priority(row) <= 2 for row in candidates
    )
    selected = []
    selected_entities = []
    world_count = 0
    india_count = 0
    for row in candidates:
        if len(selected) >= limit:
            break
        category = str(row["rss_category_slug"] or "")
        is_world = category == "world-international"
        is_india = category == "india-national"
        if len(selected) < 5 and is_world and non_world_total >= 4 and world_count >= 1:
            continue
        if len(selected) < 5 and is_india and business_markets_tech_total >= 4 and india_count >= 1:
            continue
        entities = _headline_entities(row["headline"])
        if len(selected) < 10 and entities and any(
            entities.intersection(previous) for previous in selected_entities[-2:]
        ):
            continue
        selected.append(row)
        selected_entities.append(entities)
        if is_world and len(selected) <= 5:
            world_count += 1
        if is_india and len(selected) <= 5:
            india_count += 1
    return selected


def _hydrate_story(row: Any) -> dict:
    story = dict(row)
    for key in ("source_url", "image_url"):
        if key in story:
            story[key] = _safe_http_url(story.get(key))
    # Apply metadata and unfinished-tail cleanup to stored summaries at read time.
    if "summary_60" in story:
        cleaned_summary = clean_summary_text(
            story.get("summary_60") or "",
            headline=story.get("headline") or "",
        )
        story["summary_60"] = validate_summary_word_count(cleaned_summary)
    # Detail records may contain scraped full-text. Keep the reader payload bounded.
    if story.get("content") is not None:
        story["content"] = str(story["content"])[:4000]
    raw_dims = story.get("impact_dim_slugs")
    story["impact_dims"] = [x for x in (raw_dims or "").split(",") if x]
    story["tags"] = _parse_json_list(story.get("tags"))
    story["impact_tags"] = _parse_json_list(story.get("impact_tags"))
    story["subcategories"] = _parse_json_list(story.get("subcategory_slugs"))
    story["business_impact"] = 1 if story.get("business_impact") else 0
    return story


@router.get("/categories", response_model=List[dict])
async def get_categories():
    """RSS-taxonomy categories (Sam's map) with approved-story counts."""
    with db_connection() as conn:
        rows = conn.execute(
            "SELECT COALESCE(NULLIF(rss_category_slug, ''), 'uncategorized') AS slug, "
            "COUNT(*) AS story_count FROM stories "
            "WHERE moderation_status = 'approved' "
            "AND COALESCE(NULLIF(rss_category_slug, ''), " 
            "(SELECT MIN(c2.slug) FROM story_categories sc2 JOIN categories c2 ON c2.id = sc2.category_id WHERE sc2.story_id = stories.id), "
            "'uncategorized') != 'uncategorized' "
            "GROUP BY slug"
        ).fetchall()
    counts = {row[0]: row[1] for row in rows}
    ordered = []
    seen = set()
    for cat, _sub, _kws, _excs, _pri in TAXONOMY:
        slug = slugify(cat)
        if slug in seen:
            continue
        seen.add(slug)
        ordered.append({"name": cat, "slug": slug, "story_count": counts.get(slug, 0)})
    if counts.get("uncategorized"):
        ordered.append({"name": UNCATEGORIZED, "slug": "uncategorized", "story_count": counts["uncategorized"]})
    return ordered


@router.get("/industries", response_model=List[dict])
async def get_industries():
    """RSS-taxonomy subcategories with approved-story counts, in map order."""
    with db_connection() as conn:
        rows = conn.execute(
            "SELECT COALESCE(NULLIF(rss_subcategory_slug, ''), 'uncategorized') AS slug, "
            "COUNT(*) AS story_count FROM stories "
            "WHERE moderation_status = 'approved' GROUP BY slug"
        ).fetchall()
    counts = {row[0]: row[1] for row in rows}
    ordered = []
    seen = set()
    for _cat, sub, _kws, _excs, _pri in TAXONOMY:
        slug = slugify(sub)
        if slug in seen:
            continue
        seen.add(slug)
        ordered.append({"name": sub, "slug": slug, "story_count": counts.get(slug, 0)})
    if counts.get("uncategorized"):
        ordered.append({"name": UNCATEGORIZED, "slug": "uncategorized", "story_count": counts["uncategorized"]})
    return ordered


@router.get("/impact-dimensions", response_model=List[dict])
async def get_impact_dimensions():
    """Get all impact dimensions (sub-categories) with approved-story counts."""
    with db_connection() as conn:
        rows = conn.execute(
            "SELECT d.id, d.name, d.slug, d.description, d.sort_order, "
            "(SELECT COUNT(*) FROM stories s JOIN story_impact_tags sit ON sit.story_id = s.id "
            " WHERE sit.dimension_id = d.id AND s.moderation_status = 'approved') AS story_count "
            "FROM impact_dimensions d ORDER BY d.sort_order"
        ).fetchall()
    return [dict(row) for row in rows]


@router.get("/stories", response_model=List[dict])
async def get_stories(
    response: Response,
    category: Optional[str] = Query(None, description="Category slug filter (legacy)"),
    categories: Optional[str] = Query(None, description="Comma-separated category slugs"),
    industry: Optional[str] = Query(None, description="Industry slug filter (legacy)"),
    industries: Optional[str] = Query(None, description="Comma-separated industry slugs"),
    impact: Optional[str] = Query(None, description="Impact dimension slug filter"),
    subcategories: Optional[str] = Query(None, description="Comma-separated AI subcategory slugs"),
    mode: str = Query("any", pattern=r"^(any|both)$", description="any=OR, both=AND across categories/subcategories"),
    sources: Optional[str] = Query(None, description="Comma-separated source names"),
    source_names: Optional[List[str]] = Query(None, description="Exact source names; repeat this parameter to preserve commas"),
    source: Optional[str] = Query(None, description="Source name (legacy)"),
    date_from: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="Published-from date YYYY-MM-DD (inclusive)"),
    date_to: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="Published-to date YYYY-MM-DD (inclusive)"),
    q: Optional[str] = Query(None, max_length=100, description="Free-text search across headline, summary, source"),
    sort: str = Query("newest", pattern=r"^(newest|oldest)$", description="Feed order"),
    ids: Optional[str] = Query(None, max_length=6000, description="Comma-separated saved story IDs"),
    exclude_ids: Optional[str] = Query(None, max_length=6000, description="Comma-separated story IDs to omit"),
    limit: int = Query(50, ge=1, le=500, description="Maximum number of stories"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    snapshot_max_id: Optional[int] = Query(None, ge=0, description="Maximum story ID captured when the feed was refreshed"),
):
    """Get stories with optional category, industry, impact, and search filters."""
    try:
        start_date = date.fromisoformat(date_from) if date_from else None
        end_date = date.fromisoformat(date_to) if date_to else None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Dates must be valid YYYY-MM-DD calendar dates") from exc

    def parse_ids(raw: Optional[str]) -> list[int]:
        if raw is None:
            return []
        parsed = []
        for item in raw.split(","):
            try:
                value = int(item)
                if value > 0 and value not in parsed:
                    parsed.append(value)
            except (TypeError, ValueError):
                continue
        return parsed[:500]

    include_ids = parse_ids(ids)
    omit_ids = parse_ids(exclude_ids)
    with db_connection() as conn:
        ensure_ai_columns(conn)
        # Stable feed snapshot (Dec 16 UI): capture the max approved id once
        # and pin pagination to it until the user explicitly refreshes.
        if snapshot_max_id is None:
            snapshot_row = conn.execute(
                "SELECT COALESCE(MAX(id), 0) FROM stories WHERE moderation_status = 'approved'"
            ).fetchone()
            snapshot_max_id = int(snapshot_row[0] or 0)
        response.headers["X-Feed-Snapshot-Max-Id"] = str(snapshot_max_id)

        # Push row filters into the CTE so dedupe windowing only runs over
        # matching stories. Search ranking stays outer by design.
        inner_clauses: list = ["s.id <= ?"]
        inner_params: list = [snapshot_max_id]
        # Stories without a publishable summary must never reach the reader feed.
        summary_text_sql = (
            "trim(replace(replace(replace(replace(replace(replace("
            "s.summary_60, char(9), ' '), char(10), ' '), char(13), ' '), "
            "'  ', ' '), '  ', ' '), '  ', ' '))"
        )
        summary_words_sql = (
            f"(length({summary_text_sql}) - "
            f"length(replace({summary_text_sql}, ' ', '')) + 1)"
        )
        inner_clauses.append(
            "s.summary_60 IS NOT NULL AND trim(s.summary_60) != '' "
            f"AND {summary_words_sql} >= 25"
        )
        # Uncategorized stories are over-fetched and admitted only when the deterministic
        # business relevance gate finds explicit corporate/business evidence in the headline.
        _cat_slugs = [s.strip() for s in (categories or category or "").split(",") if s.strip()] if (categories or category) else []
        # categories param wins over legacy category; split handles both (single value -> one slug)
        _cat_cond = None
        _cat_params: list = []
        if categories and _cat_slugs:
            _cat_cond = "s.rss_category_slug IN (" + ",".join("?" for _ in _cat_slugs) + ")"
            _cat_params = list(_cat_slugs)
        elif category:
            _cat_cond = "s.rss_category_slug = ?"
            _cat_params = [category]
        _sub_raw = [s.strip() for s in (subcategories or "").split(",") if s.strip()] if subcategories else []
        _sub_valid = [s for s in dict.fromkeys(_sub_raw) if s in ALL_SUBCATEGORY_SLUGS]
        _sub_cond = None
        _sub_params: list = []
        if _sub_raw and not _sub_valid:
            inner_clauses.append("0 = 1")
        else:
            if _sub_valid:
                _sub_cond = "(" + " OR ".join(
                    "s.subcategory_slugs LIKE '%\"' || ? || '\"%'" for _ in _sub_valid
                ) + ")"
                _sub_params = list(_sub_valid)
            if _cat_cond and _sub_cond:
                inner_clauses.append(f"({_cat_cond} AND {_sub_cond})" if mode == "both" else f"(({_cat_cond}) OR {_sub_cond})")
                inner_params.extend(_cat_params)
                inner_params.extend(_sub_params)
            elif _cat_cond:
                inner_clauses.append(_cat_cond)
                inner_params.extend(_cat_params)
            elif _sub_cond:
                inner_clauses.append(_sub_cond)
                inner_params.extend(_sub_params)
        _ind_slugs = [s.strip() for s in (industries or industry or "").split(",") if s.strip()] if (industries or industry) else []
        if industries and _ind_slugs:
            inner_clauses.append("s.rss_subcategory_slug IN (" + ",".join("?" for _ in _ind_slugs) + ")")
            inner_params.extend(_ind_slugs)
        elif industry:
            inner_clauses.append("s.rss_subcategory_slug = ?")
            inner_params.append(industry)
        if ids is not None:
            if include_ids:
                inner_clauses.append("s.id IN (" + ",".join("?" for _ in include_ids) + ")")
                inner_params.extend(include_ids)
            else:
                inner_clauses.append("0 = 1")
        if omit_ids:
            inner_clauses.append("s.id NOT IN (" + ",".join("?" for _ in omit_ids) + ")")
            inner_params.extend(omit_ids)
        if impact:
            inner_clauses.append(
                "s.id IN (SELECT sit2.story_id FROM story_impact_tags sit2 "
                "JOIN impact_dimensions d2 ON d2.id = sit2.dimension_id WHERE d2.slug = ?)"
            )
            inner_params.append(impact)
        _src_names_inner = (
            [name.strip() for name in source_names if name and name.strip()]
            if source_names is not None
            else [name.strip() for name in (sources or source or "").split(",") if name.strip()]
        )
        if _src_names_inner:
            inner_clauses.append("s.source_name IN (" + ",".join("?" for _ in _src_names_inner) + ")")
            inner_params.extend(_src_names_inner)
        # Frontend sends IST calendar dates; storage is UTC, so convert
        # day boundaries (IST midnight = 18:30 UTC previous day).
        start_utc = ist_day_start_utc(start_date) if start_date else None
        end_utc = ist_day_start_utc(end_date + timedelta(days=1)) if end_date else None
        if date_from:
            inner_clauses.append(
                f"COALESCE(NULLIF({sort_key_sql('s.published_at')}, ''), "
                f"{sort_key_sql('s.created_at')}) >= ?"
            )
            inner_params.append(start_utc)
        if date_to:
            inner_clauses.append(
                f"COALESCE(NULLIF({sort_key_sql('s.published_at')}, ''), "
                f"{sort_key_sql('s.created_at')}) < ?"
            )
            inner_params.append(end_utc)
        inner_where = (" AND " + " AND ".join(inner_clauses)) if inner_clauses else ""

        query = f"""
            WITH story_rows AS (
                SELECT s.id, s.headline, s.summary_60, s.source_url, s.source_name,
                       s.author, s.published_at, s.category_id, s.industry_id, s.tags,
                       s.impact_tags, s.image_url, s.is_breaking, s.moderation_status, s.created_at,
                       s.rss_category_slug, s.rss_subcategory_slug, s.subcategory_slugs,
                       s.business_impact,
                       MIN(c.name) AS category_name,
                       MIN(c.slug) AS category_slug,
                       MIN(i.name) AS industry_name,
                       MIN(i.slug) AS industry_slug,
                       ROW_NUMBER() OVER (
                           PARTITION BY s.source_name,
                                        CASE WHEN trim(s.headline) = '' THEN s.id ELSE lower(trim(s.headline)) END
                           ORDER BY COALESCE(NULLIF({sort_key_sql('s.published_at')}, ''),
                                              {sort_key_sql('s.created_at')}) DESC,
                                    s.id DESC
                       ) AS duplicate_rank
                FROM stories s
                LEFT JOIN story_categories sc ON s.id = sc.story_id
                LEFT JOIN categories c ON sc.category_id = c.id
                LEFT JOIN story_industries si ON s.id = si.story_id
                LEFT JOIN industries i ON si.industry_id = i.id
                WHERE s.moderation_status = 'approved'
                GROUP BY s.id
            )
            SELECT id, headline, summary_60, source_url, source_name,
                   author, published_at, category_id, industry_id, tags,
                   impact_tags, image_url, is_breaking, moderation_status, created_at,
                   rss_category_slug, rss_subcategory_slug, subcategory_slugs, business_impact,
                   category_name, category_slug, industry_name, industry_slug,
                   (SELECT GROUP_CONCAT(d.slug, ',')
                    FROM story_impact_tags sit
                    JOIN impact_dimensions d ON d.id = sit.dimension_id
                    WHERE sit.story_id = id) AS impact_dim_slugs
            FROM story_rows
            WHERE duplicate_rank = 1
        """
        query = query.replace(
            "WHERE s.moderation_status = 'approved'",
            "WHERE s.moderation_status = 'approved'" + inner_where,
            1,
        )
        params: list = list(inner_params)

        # Category/industry/impact/source/date filters are applied once,
        # inside the CTE above (they were previously re-applied here as a
        # redundant outer re-check with identical predicates).

        # Relevance ranking for free-text search. Every token must match at least one
        # searchable column; this ranking then favors headline and summary hits.
        # ranks by matched-word count first (all-words matches lead), then
        # headline/summary/source hits (headline weighted double), then
        # recency. Score = matchedWords * 10 + weighted hits.
        relevance_params: list = []
        relevance_expr = None
        if q:
            words = [w for w in q.strip().split() if len(w) >= 1][:8]
            if words:
                conds = []
                matched_exprs = []
                weighted_exprs = []
                for w in words:
                    pattern = word_match_pattern(w)
                    cols = ("headline", "summary_60", "source_name")
                    conds.append("(" + " OR ".join(word_match_sql(c) for c in cols) + ")")
                    for c in cols:
                        params.extend([w, pattern])
                    matched_exprs.append(
                        "(CASE WHEN " + " OR ".join(word_match_sql(c) for c in cols) + " THEN 1 ELSE 0 END)"
                    )
                    for c in cols:
                        relevance_params.extend([w, pattern])
                    weighted_exprs.append(
                        "(CASE WHEN " + word_match_sql("headline") + " THEN 2 ELSE 0 END "
                        "+ CASE WHEN " + word_match_sql("summary_60") + " THEN 1 ELSE 0 END "
                        "+ CASE WHEN " + word_match_sql("source_name") + " THEN 1 ELSE 0 END)"
                    )
                    for c in cols:
                        relevance_params.extend([w, pattern])
                query += " AND (" + " AND ".join(conds) + ")"
                relevance_expr = (
                    "(" + " + ".join(matched_exprs) + ") * 10 + (" + " + ".join(weighted_exprs) + ")"
                )

        default_newest_feed = not any((
            category, categories, industry, industries, impact, sources, source_names,
            source, date_from, date_to, ids, exclude_ids,
        )) and sort == "newest"
        order_sql = " ORDER BY "
        if relevance_expr:
            order_sql += f"({relevance_expr}) DESC, "
        direction = "ASC" if sort == "oldest" else "DESC"
        if default_newest_feed and not q:
            # Exact category/subcategory slugs from rss_taxonomy.py.
            order_sql += (
                "CASE "
                "WHEN rss_subcategory_slug = 'startups' THEN 2 "
                "WHEN rss_category_slug = 'business-economy' THEN 0 "
                "WHEN rss_category_slug = 'markets-finance' THEN 1 "
                "WHEN rss_category_slug = 'technology' THEN 2 "
                "WHEN rss_category_slug = 'india-national' THEN 3 "
                "WHEN rss_category_slug = 'world-international' THEN 4 "
                "ELSE 5 END, "
            )
        order_sql += (
            f" COALESCE(NULLIF({sort_key_sql('published_at')}, ''), "
            f"{sort_key_sql('created_at')}) {direction}, id {direction}"
        )
        # SQL-filter total (before relevance/diversify processing) for paging
        # headers. `params` here holds inner filters + q-condition params;
        # relevance_params only feed the ORDER BY expression added below.
        total_count = int(
            conn.execute(f"SELECT COUNT(*) AS n FROM ({query})", params).fetchone()[0] or 0
        )
        query += order_sql
        ordered_params = list(params) + list(relevance_params)

        cat_override = None
        ind_override = None
        if category:
            r = conn.execute("SELECT name, slug FROM categories WHERE slug = ?", (category,)).fetchone()
            if r:
                cat_override = (r[0], r[1])
        if industry:
            r = conn.execute("SELECT name, slug FROM industries WHERE slug = ?", (industry,)).fetchone()
            if r:
                ind_override = (r[0], r[1])

        # Chunked accumulation in SQL order: LIMIT/OFFSET apply to raw SQL
        # rows only as a chunking device. Rows are relevance-gated, hydrated,
        # and (for the default feed) ranked/diversified in Python, and we
        # keep fetching chunks until offset+limit *processed* rows are in
        # hand. Slicing the processed prefix makes pages disjoint and full;
        # the previous single candidate window shrank pages unpredictably.
        needed = offset + limit
        chunk_size = min(500, max(50, needed * 3))
        sql_offset = 0
        processed_rows: list = []
        selected_rows: list = []
        while True:
            chunk = conn.execute(
                query + " LIMIT ? OFFSET ?",
                [*ordered_params, chunk_size, sql_offset],
            ).fetchall()
            if not chunk:
                break
            raw_chunk_len = len(chunk)
            sql_offset += raw_chunk_len
            for row in chunk:
                if default_newest_feed and not q:
                    _row_business_ok = is_business_relevant(
                        row["headline"],
                        {"category_slug": row["rss_category_slug"]},
                        " ".join(str(dict(row).get(k) or "") for k in ("summary_60", "content")),
                    ) or bool(dict(row).get("business_impact"))
                    if not _row_business_ok:
                        continue
                story = _hydrate_story(row)
                if not story.get("summary_60"):
                    continue
                processed_rows.append(story)
            if default_newest_feed and not q:
                selected_rows = _diversify_feed_rows(
                    _rank_default_feed_rows(processed_rows), needed
                )
            else:
                selected_rows = processed_rows
            if len(selected_rows) >= needed or raw_chunk_len < chunk_size:
                break
        page_rows = selected_rows[offset:needed]
        processed_count = len(selected_rows)

    response.headers["X-Total-Count"] = str(total_count)
    response.headers["X-Feed-Offset"] = str(offset)
    response.headers["X-Feed-Limit"] = str(limit)
    response.headers["X-Feed-Processed-Count"] = str(processed_count)

    stories = []
    for story in page_rows:
        if not story.get("summary_60"):
            continue
        if cat_override is not None:
            story["category_name"], story["category_slug"] = cat_override
        if ind_override is not None:
            story["industry_name"], story["industry_slug"] = ind_override
        if story.get("rss_category_slug") in CATEGORY_NAMES:
            story["category_slug"] = story["rss_category_slug"]
            story["category_name"] = CATEGORY_NAMES[story["rss_category_slug"]]
        if story.get("rss_subcategory_slug") in SUBCATEGORY_NAMES:
            story["industry_slug"] = story["rss_subcategory_slug"]
            story["industry_name"] = SUBCATEGORY_NAMES[story["rss_subcategory_slug"]]
        stories.append(story)

    return stories


@router.get("/stories/{story_id}", response_model=dict)
async def get_story(story_id: int):
    """Get a single story by ID."""
    with db_connection() as conn:
        row = conn.execute(
            """SELECT s.*,
                   (SELECT c.name FROM story_categories sc JOIN categories c ON c.id = sc.category_id
                     WHERE sc.story_id = s.id ORDER BY c.sort_order, c.id LIMIT 1) AS category_name,
                   (SELECT c.slug FROM story_categories sc JOIN categories c ON c.id = sc.category_id
                     WHERE sc.story_id = s.id ORDER BY c.sort_order, c.id LIMIT 1) AS category_slug,
                   (SELECT i.name FROM story_industries si JOIN industries i ON i.id = si.industry_id
                     WHERE si.story_id = s.id ORDER BY si.industry_id LIMIT 1) AS industry_name,
                   (SELECT i.slug FROM story_industries si JOIN industries i ON i.id = si.industry_id
                     WHERE si.story_id = s.id ORDER BY si.industry_id LIMIT 1) AS industry_slug,
                   (SELECT GROUP_CONCAT(d.slug, ',') FROM story_impact_tags sit
                     JOIN impact_dimensions d ON d.id = sit.dimension_id
                     WHERE sit.story_id = s.id) AS impact_dim_slugs
               FROM stories s
               WHERE s.id = ? AND s.moderation_status = 'approved'""",
            (story_id,),
        ).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Story not found")

    story = _hydrate_story(row)
    # The feed uses the RSS taxonomy; apply the same mapping to detail views
    # so a story never loses its category when opened.
    category_slug = story.get("rss_category_slug") or story.get("category_slug")
    industry_slug = story.get("rss_subcategory_slug") or story.get("industry_slug")
    if category_slug in CATEGORY_NAMES:
        story["category_slug"] = category_slug
        story["category_name"] = CATEGORY_NAMES[category_slug]
    if industry_slug in SUBCATEGORY_NAMES:
        story["industry_slug"] = industry_slug
        story["industry_name"] = SUBCATEGORY_NAMES[industry_slug]
    return story


@router.get("/stories/{story_id}/connections", response_model=List[dict])
async def get_story_connections(story_id: int):
    """Return the site's persisted Matchmaker connections for a public story.

    Incoming and outgoing connections are deliberately mixed: the reader sees
    affected and affecting stories together, without directional labels.
    """
    with db_connection() as conn:
        story = conn.execute(
            "SELECT id FROM stories WHERE id = ? AND moderation_status = 'approved'",
            (story_id,),
        ).fetchone()
        if not story:
            raise HTTPException(status_code=404, detail="Story not found")

        table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'story_connections'"
        ).fetchone()
        if not table:
            return []

        rows = conn.execute(
            """SELECT sc.id AS connection_id,
                      sc.why_it_matters_hook,
                      sc.shared_force,
                      sc.relationship_type,
                      sc.hedge_level,
                      related.id,
                      related.headline,
                      related.summary_60,
                      related.source_url,
                      related.source_name,
                      related.published_at,
                      related.created_at,
                      related.image_url,
                      related.rss_category_slug
               FROM story_connections sc
               JOIN stories related
                 ON related.id = CASE
                     WHEN sc.from_story_id = ? THEN sc.to_story_id
                     ELSE sc.from_story_id
                 END
               WHERE (sc.from_story_id = ? OR sc.to_story_id = ?)
                 AND related.moderation_status = 'approved'
               ORDER BY sc.created_at DESC, sc.id DESC
               LIMIT 15""",
            (story_id, story_id, story_id),
        ).fetchall()

    result = []
    seen = set()
    for row in rows:
        related = dict(row)
        related_id = int(related["id"])
        if related_id in seen:
            continue
        seen.add(related_id)
        if not is_business_relevant(
            related.get("headline"),
            {"category_slug": related.get("rss_category_slug")},
        ) and not related.get("business_impact"):
            continue
        hydrated = _hydrate_story(related)
        result.append(hydrated)
        if len(result) >= 5:
            break
    return result
