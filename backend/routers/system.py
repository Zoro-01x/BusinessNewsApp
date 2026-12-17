"""System, frontend entry, and statistics endpoints."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse

from config import FRONTEND_DIR, get_section
from database import db_connection
from summarization import get_configured_summarizer

router = APIRouter()


@router.get("/")
async def root():
    return RedirectResponse(url="/app", status_code=307)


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


@router.get("/financial-events")
async def financial_events(limit: int = 20, priority: str | None = None, source: str | None = None):
    """Latest financial events (newest detection first). Empty if table/table data absent."""
    lim = max(1, min(100, int(limit or 20)))
    with db_connection() as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='financial_events'"
        ).fetchone()
        if not exists:
            return []
        rows = conn.execute(
            "SELECT id, source, headline, company_name, ticker, sector, event_category, "
            "description, source_url, published_at, published_local, detected_at, "
            "relevance_score, urgency, latency_seconds FROM financial_events "
            "WHERE (? IS NULL OR urgency = ?) AND (? IS NULL OR source = ?) "
            "ORDER BY detected_at DESC, id DESC LIMIT ?",
            (priority, priority, source, source, lim),
        ).fetchall()
    return [dict(r) for r in rows]


@router.get("/ops/status")
async def ops_status():
    """Operational snapshot: general scheduler, financial monitor, DB health (UTC storage)."""
    with db_connection() as conn:
        db_ok = conn.execute("SELECT 1").fetchone() is not None
        stories_total = conn.execute(
            "SELECT COUNT(*) FROM stories WHERE moderation_status = 'approved'"
        ).fetchone()[0]
        # Job-level status (one row per scheduled pass) is authoritative;
        # ingestion_runs rows are per-feed operations. Fall back to the
        # latest per-feed row only until the first job-tracked pass runs.
        job_cols = "started_at, completed_at, status, articles_found, articles_processed, errors_count"
        last_success_row = None
        jobs_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ingestion_jobs'"
        ).fetchone()
        if jobs_exists:
            last_row = conn.execute(
                f"SELECT {job_cols} FROM ingestion_jobs ORDER BY started_at DESC, id DESC LIMIT 1"
            ).fetchone()
            last_success_row = conn.execute(
                f"SELECT {job_cols} FROM ingestion_jobs "
                "WHERE status IN ('completed', 'partial') "
                "ORDER BY completed_at DESC, id DESC LIMIT 1"
            ).fetchone()
        else:
            last_row = conn.execute(
                f"SELECT {job_cols} FROM ingestion_runs ORDER BY started_at DESC, id DESC LIMIT 1"
            ).fetchone()
        runs_today = conn.execute(
            "SELECT COUNT(*) FROM ingestion_runs WHERE substr(started_at, 1, 10) = date('now')"
        ).fetchone()[0]
        fin_total = 0
        fin_by_urgency = {}
        fin_latest = None
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='financial_events'"
        ).fetchone()
        if exists:
            fin_total = conn.execute("SELECT COUNT(*) FROM financial_events").fetchone()[0]
            fin_by_urgency = {
                r["urgency"]: r["n"]
                for r in conn.execute(
                    "SELECT urgency, COUNT(*) AS n FROM financial_events GROUP BY urgency"
                ).fetchall()
            }
            top = conn.execute(
                "SELECT MAX(detected_at) FROM financial_events"
            ).fetchone()
            fin_latest = top[0] if top else None

    last_run = dict(last_row) if last_row else None
    last_successful_run = dict(last_success_row) if last_success_row else None
    next_expected = None
    overdue = False
    if last_run and last_run.get("started_at"):
        try:
            started = datetime.strptime(last_run["started_at"], "%Y-%m-%d %H:%M:%S")
            next_expected = (started + timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
            # Overdue = no successful (completed/partial) job completed
            # within the last 30 minutes (two schedule intervals).
            success_at = None
            if last_successful_run and last_successful_run.get("completed_at"):
                try:
                    success_at = datetime.strptime(
                        last_successful_run["completed_at"], "%Y-%m-%d %H:%M:%S"
                    )
                except ValueError:
                    success_at = None
            now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
            overdue = success_at is None or (now_utc - success_at) > timedelta(minutes=30)
        except ValueError:
            next_expected = None

    return {
        "database": {"ok": db_ok, "stories_total": stories_total},
        "general": {
            "schedule": "every 15 minutes (GitHub Actions cron, UTC)",
            "timezone_display": "Asia/Kolkata",
            "last_run": last_run,
            "last_successful_run": last_successful_run,
            "overdue": overdue,
            "runs_today_utc": runs_today,
            "next_expected_utc": next_expected,
        },
        "financial": {
            "configured_sources": ["NSE", "BSE", "RBI"],
            "total_events": fin_total,
            "by_urgency": fin_by_urgency,
            "latest_detected_at": fin_latest,
        },
    }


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
