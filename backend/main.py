"""
Business News App - FastAPI Backend
MVP: InShorts-style news aggregator for entrepreneurs and businessmen.
"""

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from contextlib import asynccontextmanager
import json
import threading
import time
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import sys
import os
import sqlite3

sys.path.insert(0, os.path.dirname(__file__))

from database import get_connection, init_db, seed_categories_and_industries, seed_impact_dimensions
from ingestion import ingest_feed, fetch_rss_feed, is_duplicate, hash_text, ensure_story_content
from summarization import get_summarizer, validate_summary_word_count
from connect_dots import connect_dots, ConnectDotsError, StoriesNotFoundError

# Nine-dot analysis lives in analyse.py (restored from its compiled bytecode
# because the source file was lost); load it so the endpoints keep working.
import importlib.util as _ilu
import logging
_logger = logging.getLogger("businessnewsapp")
try:
    _analyse_spec = _ilu.spec_from_file_location(
        "analyse", os.path.join(os.path.dirname(__file__), "__pycache__", "analyse.cpython-314.pyc")
    )
    analyse = _ilu.module_from_spec(_analyse_spec)
    _analyse_spec.loader.exec_module(analyse)
    analyse_story = analyse.analyse_story
    StoryNotFoundError = analyse.StoryNotFoundError
    AnalysisError = analyse.AnalysisError
except Exception:
    analyse = None
    analyse_story = None
    StoryNotFoundError = Exception
    AnalysisError = Exception
    _logger.warning("analyse module unavailable, nine-dot disabled")

# Initialize database on startup
init_db()
seed_categories_and_industries()
seed_impact_dimensions()

# Initialize summarizer (mock for MVP)
summarizer = get_summarizer("mock")


# ---------------------------------------------------------------------------
# Background news poller — fetches all enabled sources on a fixed interval.
# Config: ingestion.poll_interval_minutes (default 10). No new dependencies.
# ---------------------------------------------------------------------------
def _poll_interval_seconds() -> int:
    try:
        import yaml
        with open(os.path.join(os.path.dirname(__file__), "..", "config", "config.yaml"), "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        minutes = (cfg.get("ingestion") or {}).get("poll_interval_minutes", 10)
        return max(60, int(minutes) * 60)
    except Exception:
        return 600


def _poll_once() -> None:
    """Run one ingestion cycle across all enabled sources, then summarize."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, rss_url FROM sources WHERE enabled = 1")
    sources = cursor.fetchall()
    conn.close()
    for source in sources:
        try:
            result = ingest_feed(source["id"], source["rss_url"], source["name"])
            print("[poller] %s: found=%d processed=%d errors=%d" % (
                source["name"],
                result.get("articles_found", 0),
                result.get("articles_processed", 0),
                result.get("errors", 0),
            ))
        except Exception as exc:
            print("[poller] %s FAILED: %s" % (source["name"], exc))

    # Summarize any stories missing a summary
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, headline, content, source_name FROM stories "
            "WHERE moderation_status = 'approved' AND (summary_60 IS NULL OR summary_60 = '')"
        )
        rows = cursor.fetchall()
        if rows:
            from summarization import get_summarizer, validate_summary_word_count
            from ingestion import ensure_story_content
            summ = get_summarizer("mock")
            n = 0
            for row in rows:
                content = (row["content"] or "").strip()
                if not content:
                    content = ensure_story_content(row["id"]).strip()
                summary = summ.summarize(row["headline"], content, row["source_name"] or "")
                summary = validate_summary_word_count(summary)
                cursor.execute(
                    "UPDATE stories SET summary_60 = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (summary, row["id"]),
                )
                n += 1
            conn.commit()
            print("[poller] summarized %d stories" % n)
        conn.close()
    except Exception as exc:
        print("[poller] summarize failed: %s" % exc)


def _poller_loop() -> None:
    interval = _poll_interval_seconds()
    print("[poller] started; interval = %d seconds" % interval)
    while True:
        try:
            _poll_once()
        except Exception as exc:
            print("[poller] cycle failed: %s" % exc)
        time.sleep(interval)


@asynccontextmanager
async def _lifespan(app):
    thread = threading.Thread(target=_poller_loop, daemon=True, name="news-poller")
    thread.start()
    yield
    # Daemon thread exits with the process; nothing to clean up.


app = FastAPI(
    title="BusinessNewsApp API",
    description="InShorts-style news aggregator for entrepreneurs and businessmen",
    version="0.1.0",
    lifespan=_lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    return {
        "app": "BusinessNewsApp",
        "version": "0.1.0",
        "description": "60-word news for entrepreneurs and businessmen",
        "endpoints": {
            "stories": "/stories",
            "categories": "/categories",
            "industries": "/industries",
            "ingest": "/ingest",
            "summarize": "/summarize/{story_id}",
            "frontend": "/app",
        },
    }


@app.get("/app")
async def frontend():
    """Serve the frontend UI from the backend."""
    frontend_path = os.path.join(os.path.dirname(__file__), "..", "frontend", "index.html")
    try:
        with open(frontend_path, "r", encoding="utf-8") as f:
            html = f.read()
        from fastapi.responses import HTMLResponse
        return HTMLResponse(content=html, headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"})
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Frontend not found")


# ============================================================
# Categories
# ============================================================

@app.get("/categories", response_model=List[dict])
async def get_categories():
    """Get all active categories with their approved-story counts."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT c.id, c.name, c.slug, c.description, c.sort_order, "
        "(SELECT COUNT(*) FROM stories s "
        " JOIN story_categories sc ON sc.story_id = s.id "
        " WHERE sc.category_id = c.id AND s.moderation_status = 'approved') AS story_count "
        "FROM categories c WHERE c.is_active = 1 ORDER BY c.sort_order"
    )
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]


# ============================================================
# Industries
# ============================================================

@app.get("/industries", response_model=List[dict])
async def get_industries():
    """Get all active industries with their approved-story counts."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT i.id, i.name, i.slug, i.description, "
        "(SELECT COUNT(*) FROM stories s "
        " JOIN story_industries si ON si.story_id = s.id "
        " WHERE si.industry_id = i.id AND s.moderation_status = 'approved') AS story_count "
        "FROM industries i WHERE i.is_active = 1 ORDER BY i.name"
    )
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]


# ============================================================
# Stories / Feed
# ============================================================

def story_sort_datetime(value: Any) -> str:
    """Return a UTC sort key for both ISO and legacy RSS dates.

    Approved legacy rows keep their original ``published_at`` values, while
    newly ingested rows use ISO timestamps. Normalizing only the sort key
    keeps those rows unchanged and prevents lexicographic ordering from
    placing Wednesday before every ISO date.
    """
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


@app.get("/impact-dimensions", response_model=List[dict])
async def get_impact_dimensions():
    """Get all impact dimensions (sub-categories) with approved-story counts."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT d.id, d.name, d.slug, d.description, d.sort_order, "
        "(SELECT COUNT(*) FROM stories s JOIN story_impact_tags sit ON sit.story_id = s.id "
        " WHERE sit.dimension_id = d.id AND s.moderation_status = 'approved') AS story_count "
        "FROM impact_dimensions d ORDER BY d.sort_order"
    )
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]
@app.get("/stories", response_model=List[dict])
async def get_stories(
    category: Optional[str] = Query(None, description="Category slug filter (legacy)"),
    categories: Optional[str] = Query(None, description="Comma-separated category slugs"),
    industry: Optional[str] = Query(None, description="Industry slug filter (legacy)"),
    industries: Optional[str] = Query(None, description="Comma-separated industry slugs"),
    impact: Optional[str] = Query(None, description="Impact dimension slug filter"),
    q: Optional[str] = Query(None, description="Free-text search across headline, summary, source"),
    limit: int = Query(50, description="Maximum number of stories"),
    offset: int = Query(0, description="Offset for pagination"),
):
    """Get stories with optional category and industry filters."""
    conn = get_connection()
    conn.create_function(
        "story_sort_datetime", 1, story_sort_datetime, deterministic=True
    )
    cursor = conn.cursor()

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
               (SELECT GROUP_CONCAT(d.slug, ',') FROM story_impact_tags sit JOIN impact_dimensions d ON d.id = sit.dimension_id WHERE sit.story_id = id) AS impact_dim_slugs
        FROM story_rows
        WHERE duplicate_rank = 1
    """
    params = []

    if categories:
        slugs = [s.strip() for s in categories.split(",") if s.strip()]
        if slugs:
            placeholders = ",".join("?" for _ in slugs)
            query += " AND id IN (SELECT sc.story_id FROM story_categories sc JOIN categories c ON c.id = sc.category_id WHERE c.slug IN (" + placeholders + "))"
            params.extend(slugs)
    elif category:
        query += " AND id IN (SELECT sc.story_id FROM story_categories sc JOIN categories c ON c.id = sc.category_id WHERE c.slug = ?)"
        params.append(category)

    if industries:
        slugs = [s.strip() for s in industries.split(",") if s.strip()]
        if slugs:
            placeholders = ",".join("?" for _ in slugs)
            query += " AND id IN (SELECT si.story_id FROM story_industries si JOIN industries i ON i.id = si.industry_id WHERE i.slug IN (" + placeholders + "))"
            params.extend(slugs)
    elif industry:
        query += " AND id IN (SELECT si.story_id FROM story_industries si JOIN industries i ON i.id = si.industry_id WHERE i.slug = ?)"
        params.append(industry)

    if impact:
        query += " AND id IN (SELECT sit.story_id FROM story_impact_tags sit JOIN impact_dimensions d ON d.id = sit.dimension_id WHERE d.slug = ?)"
        params.append(impact)

    if q:
        # Split into words, match ANY word, not exact phrase. "political news" must match stories with "political" OR "news".
        words = [w for w in q.strip().split() if len(w) >= 2]
        if words:
            conds = []
            for w in words:
                like = "%" + w + "%"
                conds.append("(headline LIKE ? OR summary_60 LIKE ? OR source_name LIKE ?)")
                params.extend([like, like, like])
            query += " AND (" + " OR ".join(conds) + ")"

    query += " ORDER BY COALESCE(NULLIF(story_sort_datetime(published_at), ''), story_sort_datetime(created_at)) DESC, id DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    cursor.execute(query, params)
    rows = cursor.fetchall()

    # Preserve display semantics: when a category/industry filter is active, show
    # that category/industry on each card (mirrors the previous join behaviour).
    _cat_override = None
    _ind_override = None
    if category:
        cursor.execute("SELECT name, slug FROM categories WHERE slug = ?", (category,))
        _r = cursor.fetchone()
        if _r:
            _cat_override = (_r[0], _r[1])
    if industry:
        cursor.execute("SELECT name, slug FROM industries WHERE slug = ?", (industry,))
        _r = cursor.fetchone()
        if _r:
            _ind_override = (_r[0], _r[1])

    conn.close()

    stories = []
    for row in rows:
        story = dict(row)
        if _cat_override is not None:
            story["category_name"] = _cat_override[0]
            story["category_slug"] = _cat_override[1]
        if _ind_override is not None:
            story["industry_name"] = _ind_override[0]
            story["industry_slug"] = _ind_override[1]
        # impact dimensions (sub-categories)
        raw = story.get("impact_dim_slugs")
        story["impact_dims"] = [x for x in (raw or "").split(",") if x]
        # Parse tags
        if story.get("tags"):
            try:
                import json
                story["tags"] = json.loads(story["tags"])
            except:
                story["tags"] = []
        else:
            story["tags"] = []
        # Parse impact tags
        if story.get("impact_tags"):
            try:
                import json
                story["impact_tags"] = json.loads(story["impact_tags"])
            except:
                story["impact_tags"] = []
        else:
            story["impact_tags"] = []
        stories.append(story)

    return stories


@app.get("/stories/{story_id}", response_model=dict)
async def get_story(story_id: int):
    """Get a single story by ID."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """SELECT s.*,
               (SELECT c.name FROM story_categories sc JOIN categories c ON c.id = sc.category_id
                 WHERE sc.story_id = s.id ORDER BY c.sort_order, c.id LIMIT 1) AS category_name,
               (SELECT c.slug FROM story_categories sc JOIN categories c ON c.id = sc.category_id
                 WHERE sc.story_id = s.id ORDER BY c.sort_order, c.id LIMIT 1) AS category_slug,
               (SELECT i.name FROM story_industries si JOIN industries i ON i.id = si.industry_id
                 WHERE si.story_id = s.id ORDER BY si.industry_id LIMIT 1) AS industry_name,
               (SELECT i.slug FROM story_industries si JOIN industries i ON i.id = si.industry_id
                 WHERE si.story_id = s.id ORDER BY si.industry_id LIMIT 1) AS industry_slug
           FROM stories s
           WHERE s.id = ?""",
        (story_id,),
    )
    row = cursor.fetchone()
    conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="Story not found")

    return dict(row)


# ============================================================
# Connect the Dots — multi-story analysis
# ============================================================
# Nine-dot analysis
# ============================================================

@app.get("/api/stories/{story_id}/analysis", response_model=dict)
async def get_story_analysis(story_id: int):
    """Return the saved nine-dot analysis for a story, if any."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, dots_json, strategic_lens, sources_json, created_at, version "
        "FROM analyses WHERE story_id = ? ORDER BY version DESC, id DESC LIMIT 1",
        (story_id,),
    )
    row = cursor.fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="No analysis saved yet")
    return {
        "analysis_id": row["id"],
        "story_id": story_id,
        "dots": json.loads(row["dots_json"]) if row["dots_json"] else [],
        "strategic_lens": row["strategic_lens"],
        "sources": json.loads(row["sources_json"]) if row["sources_json"] else [],
        "created_at": row["created_at"],
        "version": row["version"],
    }


@app.post("/api/stories/{story_id}/analyse-9dot", response_model=dict)
async def analyse_story_endpoint(story_id: int):
    """Generate, validate, and save a nine-dot analysis for a story."""
    if analyse is None:
        raise HTTPException(status_code=503, detail="nine-dot analysis unavailable")
    try:
        return analyse_story(story_id)
    except StoryNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except AnalysisError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# ============================================================

@app.post("/api/stories/connect-dots", response_model=dict)
async def connect_dots_endpoint(story_ids: List[int]):
    """Generate a multi-story 'Connect the Dots' analysis.

    Accepts a list of story IDs (2-11+). Returns a 5-layer analysis:
    Evidence, Intent, Impact, Possibilities, Chances.
    """
    try:
        return connect_dots(story_ids)
    except StoriesNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ConnectDotsError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


# ============================================================
# Ingestion
# ============================================================

@app.post("/ingest")
async def ingest_news(source_url: Optional[str] = None):
    """Ingest news from RSS feeds. If source_url provided, ingest only that source."""
    conn = get_connection()
    cursor = conn.cursor()

    if source_url:
        cursor.execute("SELECT id, name, rss_url FROM sources WHERE rss_url = ? AND enabled = 1", (source_url,))
        sources = cursor.fetchall()
    else:
        cursor.execute("SELECT id, name, rss_url FROM sources WHERE enabled = 1")
        sources = cursor.fetchall()

    conn.close()

    results = []
    for source in sources:
        result = ingest_feed(source["id"], source["rss_url"], source["name"])
        results.append({
            "source_id": source["id"],
            "source_name": source["name"],
            **result,
        })

    return {"ingestion_results": results}


@app.post("/sources")
async def add_source(name: str, rss_url: str, website_url: Optional[str] = None):
    """Add a new RSS source."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO sources (name, website_url, rss_url) VALUES (?, ?, ?)",
            (name, website_url, rss_url),
        )
        conn.commit()
        source_id = cursor.lastrowid
        conn.close()
        return {"id": source_id, "name": name, "rss_url": rss_url, "status": "added"}
    except sqlite3.IntegrityError:
        conn.close()
        raise HTTPException(status_code=400, detail="Source URL already exists")


@app.get("/sources", response_model=List[dict])
async def get_sources():
    """Get all configured RSS sources."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM sources ORDER BY name")
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]


# ============================================================
# Summarization
# ============================================================

@app.post("/summarize/{story_id}")
async def summarize_story(story_id: int):
    """Generate AI summary for a specific story."""
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT headline, content, source_name FROM stories WHERE id = ?", (story_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Story not found")

    headline = row["headline"]
    content = (row["content"] or "").strip()
    source_name = row["source_name"] or ""

    # Full text is fetched lazily when the story has no stored article body.
    if not content:
        content = ensure_story_content(story_id).strip()

    # Generate summary
    summary = summarizer.summarize(headline, content, source_name)
    summary = validate_summary_word_count(summary)

    # Check if summary already exists
    cursor.execute("SELECT id FROM article_summaries WHERE story_id = ?", (story_id,))
    existing = cursor.fetchone()

    if existing:
        cursor.execute(
            "UPDATE article_summaries SET summary = ?, generated_at = CURRENT_TIMESTAMP, "
            "model_name = ?, model_version = ? WHERE story_id = ?",
            (summary, summarizer.model_name, summarizer.model_version, story_id),
        )
    else:
        cursor.execute(
            """INSERT INTO article_summaries (story_id, summary, model_name, model_version,
                                              moderation_status, impact_score)
               VALUES (?, ?, ?, ?, 'pending', 0.0)""",
            (story_id, summary, summarizer.model_name, summarizer.model_version),
        )

    # Publish the summary on the story card as well, so the feed shows it
    # instead of the "Summary unavailable." placeholder.
    cursor.execute(
        "UPDATE stories SET summary_60 = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (summary, story_id),
    )

    conn.commit()
    conn.close()

    return {
        "story_id": story_id,
        "summary": summary,
        "word_count": len(summary.split()),
        "saved_to": ["stories.summary_60", "article_summaries.summary"],
    }


@app.post("/summarize-all")
async def summarize_all_pending():
    """Generate summaries for approved stories whose card summary is missing.

    Stories that already show a summary are left untouched, so the preserved
    approved library is never silently rewritten in bulk.
    """
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """SELECT s.id, s.headline, s.content, s.source_name
           FROM stories s
           WHERE s.moderation_status = 'approved'
             AND (s.summary_60 IS NULL OR s.summary_60 = '')
           LIMIT 50"""
    )
    rows = cursor.fetchall()

    results = []
    for row in rows:
        content = (row["content"] or "").strip()
        if not content:
            content = ensure_story_content(row["id"]).strip()
        summary = summarizer.summarize(row["headline"], content, row["source_name"] or "")
        summary = validate_summary_word_count(summary)

        cursor.execute(
            """INSERT OR REPLACE INTO article_summaries (story_id, summary, model_name,
                                                          model_version, moderation_status, impact_score)
               VALUES (?, ?, ?, ?, 'pending', 0.0)""",
            (row["id"], summary, summarizer.model_name, summarizer.model_version),
        )
        # Keep the card text in sync with the saved summary.
        cursor.execute(
            "UPDATE stories SET summary_60 = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (summary, row["id"]),
        )
        results.append({"story_id": row["id"], "summary": summary, "word_count": len(summary.split())})

    conn.commit()
    conn.close()

    return {
        "summarized": len(results),
        "results": results,
        "saved_to": ["stories.summary_60", "article_summaries.summary"],
        "skipped_existing": True,
    }


# ============================================================
# Moderation
# ============================================================

@app.get("/moderation/pending", response_model=List[dict])
async def get_pending_moderation():
    """Get stories awaiting moderation approval."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """SELECT s.id, s.headline, s.summary_60, s.source_name, s.created_at,
                  s.moderation_status
           FROM stories s
           WHERE s.moderation_status = 'pending'
           ORDER BY s.created_at DESC"""
    )
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]


@app.post("/moderation/{story_id}/approve")
async def approve_story(story_id: int):
    """Approve a story for publication."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE stories SET moderation_status = 'approved', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (story_id,),
    )
    if cursor.rowcount == 0:
        conn.close()
        raise HTTPException(status_code=404, detail="Story not found")
    conn.commit()
    conn.close()
    return {"story_id": story_id, "status": "approved"}


@app.post("/moderation/{story_id}/reject")
async def reject_story(story_id: int):
    """Reject a story."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE stories SET moderation_status = 'rejected', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (story_id,),
    )
    if cursor.rowcount == 0:
        conn.close()
        raise HTTPException(status_code=404, detail="Story not found")
    conn.commit()
    conn.close()
    return {"story_id": story_id, "status": "rejected"}


# ============================================================
# Stats
# ============================================================

@app.get("/stats", response_model=dict)
async def get_stats():
    """Get application statistics."""
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM stories WHERE moderation_status = 'approved'")
    total_stories = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM stories WHERE moderation_status = 'pending'")
    pending_stories = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM categories WHERE is_active = 1")
    total_categories = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM industries WHERE is_active = 1")
    total_industries = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM sources WHERE enabled = 1")
    total_sources = cursor.fetchone()[0]

    conn.close()

    return {
        "total_stories": total_stories,
        "pending_stories": pending_stories,
        "total_categories": total_categories,
        "total_industries": total_industries,
        "total_sources": total_sources,
        "summarizer": summarizer.get_info(),
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
