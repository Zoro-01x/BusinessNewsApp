"""System, frontend entry, and statistics endpoints."""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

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


@router.get("/sw.js", include_in_schema=False)
async def service_worker():
    """Serve the service worker at root so it can control the /app route."""
    worker_path = FRONTEND_DIR / "sw.js"
    if not worker_path.exists():
        raise HTTPException(status_code=404, detail="Service worker not found")
    return FileResponse(
        worker_path,
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"},
    )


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


def _db_row_get(row, key):
    if row is None:
        return None
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return None


def _parse_db_timestamp(value):
    """Parse a naive UTC DB timestamp ('%Y-%m-%d %H:%M:%S'); None if missing/invalid."""
    if not value:
        return None
    try:
        return datetime.strptime(str(value).strip(), "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return None


def summarize_ingestion_status(latest_attempt, latest_completed, now_utc):
    """Scheduler health from job rows. Only status='completed' counts as success.

    - next_expected_utc: latest attempt's start + 5 min (None if missing/invalid).
    - overdue: True unless a fully completed job finished within the last
      10 minutes (two schedule intervals). Missing/invalid completion
      history therefore reports overdue, never a false healthy status.
    `now_utc` is a naive UTC datetime (DB timestamps are naive UTC).
    """
    attempt_started = _parse_db_timestamp(_db_row_get(latest_attempt, "started_at"))
    next_expected = (
        (attempt_started + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
        if attempt_started else None
    )
    completed_at = (
        _parse_db_timestamp(_db_row_get(latest_completed, "completed_at"))
        if latest_completed else None
    )
    overdue = completed_at is None or (now_utc - completed_at) > timedelta(minutes=10)
    return {"next_expected_utc": next_expected, "overdue": overdue}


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
        last_completed_row = None
        last_partial_row = None
        jobs_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ingestion_jobs'"
        ).fetchone()
        if jobs_exists:
            # Latest attempted (any status), latest fully completed, and
            # latest partial are reported separately; only 'completed'
            # counts as a successful run.
            last_row = conn.execute(
                f"SELECT {job_cols} FROM ingestion_jobs ORDER BY started_at DESC, id DESC LIMIT 1"
            ).fetchone()
            last_completed_row = conn.execute(
                f"SELECT {job_cols} FROM ingestion_jobs "
                "WHERE status = 'completed' "
                "ORDER BY completed_at DESC, id DESC LIMIT 1"
            ).fetchone()
            last_partial_row = conn.execute(
                f"SELECT {job_cols} FROM ingestion_jobs "
                "WHERE status = 'partial' "
                "ORDER BY completed_at DESC, id DESC LIMIT 1"
            ).fetchone()
        else:
            last_row = conn.execute(
                f"SELECT {job_cols} FROM ingestion_runs ORDER BY started_at DESC, id DESC LIMIT 1"
            ).fetchone()
        now_utc = datetime.now(timezone.utc)
        today_ist = now_utc.astimezone(IST).date()
        start_utc = datetime.combine(today_ist, time.min, tzinfo=IST).astimezone(timezone.utc)
        end_utc = datetime.combine(today_ist + timedelta(days=1), time.min, tzinfo=IST).astimezone(timezone.utc)
        runs_today = conn.execute(
            "SELECT COUNT(*) FROM ingestion_runs WHERE started_at >= ? AND started_at < ?",
            (start_utc.strftime("%Y-%m-%d %H:%M:%S"), end_utc.strftime("%Y-%m-%d %H:%M:%S")),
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

        # Stage 1: per-publisher health. Sources are never disabled here;
        # an alert flag fires once the consecutive-failure streak reaches
        # the configured threshold (ingestion.failure_alert_threshold).
        publishers = []
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_health'"
        ).fetchone():
            try:
                threshold = max(1, int(get_section("ingestion").get("failure_alert_threshold", 5)))
            except (TypeError, ValueError):
                threshold = 5
            for r in conn.execute(
                "SELECT s.name, h.consecutive_failures, h.last_attempt, h.last_success, "
                "h.last_error, h.next_retry_at FROM source_health h "
                "JOIN sources s ON s.id = h.source_id "
                "ORDER BY h.consecutive_failures DESC, s.name"
            ).fetchall():
                publishers.append({
                    "name": r["name"],
                    "consecutive_failures": int(r["consecutive_failures"] or 0),
                    "last_attempt": r["last_attempt"],
                    "last_success": r["last_success"],
                    "last_error": r["last_error"],
                    "next_retry_at": r["next_retry_at"],
                    "alert": int(r["consecutive_failures"] or 0) >= threshold,
                })

    last_run = dict(last_row) if last_row else None
    last_completed_run = dict(last_completed_row) if last_completed_row else None
    latest_partial_run = dict(last_partial_row) if last_partial_row else None
    _summary = summarize_ingestion_status(
        last_run, last_completed_run, datetime.now(timezone.utc).replace(tzinfo=None)
    )
    next_expected = _summary["next_expected_utc"]
    next_expected_ist = (
        datetime.strptime(next_expected, "%Y-%m-%d %H:%M:%S")
        .replace(tzinfo=timezone.utc).astimezone(IST).strftime("%Y-%m-%d %H:%M:%S")
        if next_expected else None
    )
    overdue = _summary["overdue"]

    return {
        "database": {"ok": db_ok, "stories_total": stories_total},
        "general": {
            "schedule": "60-second external collector + 5-minute GitHub fallback (displayed in IST; scheduler uses UTC internally)",
            "timezone_display": "IST (Asia/Kolkata)",
            "last_run": last_run,
            "latest_attempted_run": last_run,
            "last_successful_run": last_completed_run,
            "latest_completed_run": last_completed_run,
            "latest_partial_run": latest_partial_run,
            "overdue": overdue,
            "runs_today_ist": runs_today,
            "next_expected_ist": next_expected_ist,
            # Retain UTC fields for API clients during the display-timezone transition.
            "runs_today_utc": runs_today,
            "next_expected_utc": next_expected,
            "publishers": publishers,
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
