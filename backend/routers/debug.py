"""Read-only public diagnostics for recently ingested stories.

This endpoint intentionally exposes only fields already present in the public
story feed. Keep this allowlist narrow; never add credentials or internal data.
"""
from datetime import datetime, timedelta, timezone
import json

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from database import db_connection

router = APIRouter()


def _parse_glossary(value):
    if not value:
        return []
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def _normalise_limit(value):
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError, OverflowError):
        parsed = 20
    return max(1, min(50, parsed))


def _iso_timestamp(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _recent_payload(conn, limit, now=None):
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    columns = {
        column[0] for column in conn.execute("SELECT * FROM stories LIMIT 0").description
    }
    glossary_expr = "glossary_json" if "glossary_json" in columns else "NULL AS glossary_json"
    why_expr = "why_it_matters" if "why_it_matters" in columns else "NULL AS why_it_matters"
    category_expr = (
        "COALESCE(NULLIF(s.rss_category_slug, ''), c.name, '')"
        if "rss_category_slug" in columns
        else "COALESCE(c.name, '')"
    )

    stats_row = conn.execute(
        "SELECT COUNT(*) AS total_stories, "
        "SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END) AS stories_last_24h, "
        "MAX(created_at) AS last_ingested_at "
        "FROM stories WHERE moderation_status = 'approved'",
        (cutoff,),
    ).fetchone()
    recent_context = conn.execute(
        f"SELECT {glossary_expr}, {why_expr} FROM stories "
        "WHERE moderation_status = 'approved' AND created_at >= ?",
        (cutoff,),
    ).fetchall()
    stories_with_glossary = sum(
        1 for row in recent_context if _parse_glossary(row["glossary_json"])
    )
    stories_with_why = sum(
        1 for row in recent_context
        if str(row["why_it_matters"] or "").strip()
    )

    rows = conn.execute(
        f"SELECT s.id, s.headline, s.summary_60, s.source_url, s.source_name, "
        f"s.published_at, s.created_at, s.image_url, {category_expr} AS category, "
        f"{glossary_expr}, {why_expr} "
        "FROM stories s LEFT JOIN categories c ON c.id = s.category_id "
        "WHERE s.moderation_status = 'approved' "
        "ORDER BY s.created_at DESC, s.id DESC LIMIT ?",
        (limit,),
    ).fetchall()

    stories = []
    for row in rows:
        summary = str(row["summary_60"] or "")
        stories.append({
            "id": int(row["id"]),
            "title": str(row["headline"] or ""),
            "source": str(row["source_name"] or ""),
            "category": str(row["category"] or ""),
            "url": str(row["source_url"] or ""),
            "published_at": _iso_timestamp(row["published_at"]),
            "ingested_at": _iso_timestamp(row["created_at"]),
            "summary": summary,
            "summary_word_count": len(summary.split()),
            "glossary": _parse_glossary(row["glossary_json"]),
            "why_it_matters": row["why_it_matters"] or None,
            "has_image": bool(str(row["image_url"] or "").strip()),
        })

    return {
        "generated_at": now.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "stats": {
            "stories_last_24h": int(stats_row["stories_last_24h"] or 0),
            "stories_with_glossary_last_24h": stories_with_glossary,
            "stories_with_why_it_matters_last_24h": stories_with_why,
            "last_ingested_at": _iso_timestamp(stats_row["last_ingested_at"]),
            "total_stories": int(stats_row["total_stories"] or 0),
        },
        "stories": stories,
    }


@router.get("/api/debug/recent")
async def recent_debug_stories(limit: str = Query("20")):
    """Return a bounded, allowlisted view of recent public stories (read-only)."""
    safe_limit = _normalise_limit(limit)
    try:
        with db_connection() as conn:
            payload = _recent_payload(conn, safe_limit)
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})
    except Exception:
        return JSONResponse(
            {"error": "unavailable"},
            status_code=503,
            headers={"Cache-Control": "no-store"},
        )
