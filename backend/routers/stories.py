"""Story feed, category, industry, and impact-dimension endpoints."""

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import re
from typing import Any, List, Optional

from fastapi import APIRouter, HTTPException, Query

from database import db_connection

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


def word_match(text: Any, word: str) -> int:
    """Return 1 if `word` appears on word boundaries in `text`, else 0."""
    if not text or not word:
        return 0
    return 1 if re.search(rf"\b{re.escape(word)}\b", str(text), re.IGNORECASE) else 0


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


def _hydrate_story(row: Any) -> dict:
    story = dict(row)
    raw_dims = story.get("impact_dim_slugs")
    story["impact_dims"] = [x for x in (raw_dims or "").split(",") if x]
    story["tags"] = _parse_json_list(story.get("tags"))
    story["impact_tags"] = _parse_json_list(story.get("impact_tags"))
    return story


@router.get("/categories", response_model=List[dict])
async def get_categories():
    """Get all active categories with their approved-story counts."""
    with db_connection() as conn:
        rows = conn.execute(
            "SELECT c.id, c.name, c.slug, c.description, c.sort_order, "
            "(SELECT COUNT(*) FROM stories s "
            " JOIN story_categories sc ON sc.story_id = s.id "
            " WHERE sc.category_id = c.id AND s.moderation_status = 'approved') AS story_count "
            "FROM categories c WHERE c.is_active = 1 ORDER BY c.sort_order"
        ).fetchall()
    return [dict(row) for row in rows]


@router.get("/industries", response_model=List[dict])
async def get_industries():
    """Get all active impact subcategories with their approved-story counts."""
    with db_connection() as conn:
        rows = conn.execute(
            "SELECT i.id, i.name, i.slug, i.description, "
            "(SELECT COUNT(*) FROM stories s "
            " JOIN story_industries si ON si.story_id = s.id "
            " WHERE si.industry_id = i.id AND s.moderation_status = 'approved') AS story_count "
            "FROM industries i WHERE i.is_active = 1 ORDER BY i.name"
        ).fetchall()
    return [dict(row) for row in rows]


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
    category: Optional[str] = Query(None, description="Category slug filter (legacy)"),
    categories: Optional[str] = Query(None, description="Comma-separated category slugs"),
    industry: Optional[str] = Query(None, description="Industry slug filter (legacy)"),
    industries: Optional[str] = Query(None, description="Comma-separated industry slugs"),
    impact: Optional[str] = Query(None, description="Impact dimension slug filter"),
    q: Optional[str] = Query(None, description="Free-text search across headline, summary, source"),
    limit: int = Query(50, ge=1, le=500, description="Maximum number of stories"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
):
    """Get stories with optional category, industry, impact, and search filters."""
    with db_connection() as conn:
        conn.create_function("story_sort_datetime", 1, story_sort_datetime, deterministic=True)
        conn.create_function("word_match", 2, word_match, deterministic=True)

        query = """
            WITH story_rows AS (
                SELECT s.id, s.headline, s.summary_60, s.source_url, s.source_name,
                       s.author, s.published_at, s.category_id, s.industry_id, s.tags,
                       s.impact_tags, s.image_url, s.is_breaking, s.moderation_status, s.created_at,
                       MIN(c.name) AS category_name,
                       MIN(c.slug) AS category_slug,
                       MIN(i.name) AS industry_name,
                       MIN(i.slug) AS industry_slug,
                       ROW_NUMBER() OVER (
                           PARTITION BY s.source_name,
                                        CASE WHEN trim(s.headline) = '' THEN s.id ELSE lower(trim(s.headline)) END
                           ORDER BY COALESCE(NULLIF(story_sort_datetime(s.published_at), ''),
                                              story_sort_datetime(s.created_at)) DESC,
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
                   category_name, category_slug, industry_name, industry_slug,
                   (SELECT GROUP_CONCAT(d.slug, ',')
                    FROM story_impact_tags sit
                    JOIN impact_dimensions d ON d.id = sit.dimension_id
                    WHERE sit.story_id = id) AS impact_dim_slugs
            FROM story_rows
            WHERE duplicate_rank = 1
        """
        params: list = []

        if categories:
            slugs = [s.strip() for s in categories.split(",") if s.strip()]
            if slugs:
                placeholders = ",".join("?" for _ in slugs)
                query += (
                    " AND id IN (SELECT sc.story_id FROM story_categories sc "
                    f"JOIN categories c ON c.id = sc.category_id WHERE c.slug IN ({placeholders}))"
                )
                params.extend(slugs)
        elif category:
            query += (
                " AND id IN (SELECT sc.story_id FROM story_categories sc "
                "JOIN categories c ON c.id = sc.category_id WHERE c.slug = ?)"
            )
            params.append(category)

        if industries:
            slugs = [s.strip() for s in industries.split(",") if s.strip()]
            if slugs:
                placeholders = ",".join("?" for _ in slugs)
                query += (
                    " AND id IN (SELECT si.story_id FROM story_industries si "
                    f"JOIN industries i ON i.id = si.industry_id WHERE i.slug IN ({placeholders}))"
                )
                params.extend(slugs)
        elif industry:
            query += (
                " AND id IN (SELECT si.story_id FROM story_industries si "
                "JOIN industries i ON i.id = si.industry_id WHERE i.slug = ?)"
            )
            params.append(industry)

        if impact:
            query += (
                " AND id IN (SELECT sit.story_id FROM story_impact_tags sit "
                "JOIN impact_dimensions d ON d.id = sit.dimension_id WHERE d.slug = ?)"
            )
            params.append(impact)

        # Relevance ranking for free-text search (Sam, 11 Dec: OR + recency
        # put unrelated newest matches first, e.g. a promo page for
        # "interest rates"). Candidates still match ANY word, but ORDER BY
        # ranks by matched-word count first (all-words matches lead), then
        # headline/summary/source hits (headline weighted double), then
        # recency. Score = matchedWords * 10 + weighted hits.
        relevance_params: list = []
        relevance_expr = None
        if q:
            words = [w for w in q.strip().split() if len(w) >= 2]
            if words:
                conds = []
                matched_exprs = []
                weighted_exprs = []
                for w in words:
                    conds.append(
                        "(word_match(headline, ?) OR word_match(summary_60, ?) OR word_match(source_name, ?))"
                    )
                    params.extend([w, w, w])
                    matched_exprs.append(
                        "(CASE WHEN word_match(headline, ?) OR word_match(summary_60, ?) "
                        "OR word_match(source_name, ?) THEN 1 ELSE 0 END)"
                    )
                    weighted_exprs.append(
                        "(CASE WHEN word_match(headline, ?) THEN 2 ELSE 0 END "
                        "+ CASE WHEN word_match(summary_60, ?) THEN 1 ELSE 0 END "
                        "+ CASE WHEN word_match(source_name, ?) THEN 1 ELSE 0 END)"
                    )
                    relevance_params.extend([w, w, w, w, w, w])
                query += " AND (" + " OR ".join(conds) + ")"
                relevance_expr = (
                    "(" + " + ".join(matched_exprs) + ") * 10 + (" + " + ".join(weighted_exprs) + ")"
                )

        order_sql = " ORDER BY "
        if relevance_expr:
            order_sql += f"({relevance_expr}) DESC, "
        order_sql += (
            " COALESCE(NULLIF(story_sort_datetime(published_at), ''), "
            "story_sort_datetime(created_at)) DESC, id DESC LIMIT ? OFFSET ?"
        )
        query += order_sql
        params.extend(relevance_params)
        params.extend([limit, offset])

        rows = conn.execute(query, params).fetchall()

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

    stories = []
    for row in rows:
        story = _hydrate_story(row)
        if cat_override is not None:
            story["category_name"], story["category_slug"] = cat_override
        if ind_override is not None:
            story["industry_name"], story["industry_slug"] = ind_override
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
               WHERE s.id = ?""",
            (story_id,),
        ).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Story not found")

    return _hydrate_story(row)
