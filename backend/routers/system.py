"""System, frontend entry, and statistics endpoints."""

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse

from config import FRONTEND_DIR, get_section
from database import db_connection
from summarization import get_configured_summarizer

router = APIRouter()


@router.get("/")
async def root():
    app_cfg = get_section("app")
    return {
        "app": "BusinessNewsApp",
        "version": app_cfg.get("version", "0.1.0"),
        "description": app_cfg.get("description", "60-word news for entrepreneurs and businessmen"),
        "endpoints": {
            "stories": "/stories",
            "categories": "/categories",
            "industries": "/industries",
            "ingest": "/ingest",
            "summarize": "/summarize/{story_id}",
            "frontend": "/app",
            "health": "/health",
        },
    }


@router.get("/health")
async def health():
    """Health check endpoint."""
    with db_connection() as conn:
        conn.execute("SELECT 1").fetchone()
    return {"status": "ok"}


@router.get("/app")
async def frontend():
    """Serve the frontend UI from the backend."""
    frontend_path = FRONTEND_DIR / "index.html"
    try:
        html = frontend_path.read_text(encoding="utf-8")
        return HTMLResponse(
            content=html,
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Frontend not found") from exc


@router.get("/stats", response_model=dict)
async def get_stats():
    """Get application statistics."""
    with db_connection() as conn:
        total_stories = conn.execute(
            "SELECT COUNT(*) FROM stories WHERE moderation_status = 'approved'"
        ).fetchone()[0]
        pending_stories = conn.execute(
            "SELECT COUNT(*) FROM stories WHERE moderation_status = 'pending'"
        ).fetchone()[0]
        total_categories = conn.execute(
            "SELECT COUNT(*) FROM categories WHERE is_active = 1"
        ).fetchone()[0]
        total_industries = conn.execute(
            "SELECT COUNT(*) FROM industries WHERE is_active = 1"
        ).fetchone()[0]
        total_sources = conn.execute(
            "SELECT COUNT(*) FROM sources WHERE enabled = 1"
        ).fetchone()[0]

    return {
        "total_stories": total_stories,
        "pending_stories": pending_stories,
        "total_categories": total_categories,
        "total_industries": total_industries,
        "total_sources": total_sources,
        "summarizer": get_configured_summarizer().get_info(),
    }
