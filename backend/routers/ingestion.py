"""RSS ingestion and source management endpoints."""

import sqlite3
import time
from typing import List, Optional

from fastapi import APIRouter, HTTPException

from database import db_connection, ensure_ingestion_jobs, ensure_source_health
from ingestion import ingest_feed

router = APIRouter()


@router.post("/ingest")
async def ingest_news(source_url: Optional[str] = None):
    """Ingest news from RSS feeds. If source_url provided, ingest only that source."""
    with db_connection() as conn:
        if source_url:
            sources = conn.execute(
                "SELECT id, name, rss_url FROM sources WHERE rss_url = ? AND enabled = 1",
                (source_url,),
            ).fetchall()
        else:
            sources = conn.execute(
                "SELECT id, name, rss_url FROM sources WHERE enabled = 1"
            ).fetchall()

    results = []
    for source in sources:
        result = ingest_feed(source["id"], source["rss_url"], source["name"])
        results.append({
            "source_id": source["id"],
            "source_name": source["name"],
            **result,
        })

    return {"ingestion_results": results}


@router.post("/sources")
async def add_source(name: str, rss_url: str, website_url: Optional[str] = None):
    """Add a new RSS source."""
    with db_connection() as conn:
        try:
            cursor = conn.execute(
                "INSERT INTO sources (name, website_url, rss_url) VALUES (?, ?, ?)",
                (name, website_url, rss_url),
            )
            conn.commit()
            return {"id": cursor.lastrowid, "name": name, "rss_url": rss_url, "status": "added"}
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=400, detail="Source URL already exists") from exc


@router.get("/sources", response_model=List[dict])
async def get_sources():
    """Get all configured RSS sources."""
    with db_connection() as conn:
        rows = conn.execute("SELECT * FROM sources ORDER BY name").fetchall()
    return [dict(row) for row in rows]


@router.post("/ingest/collect")
def ingest_collect():
    """Fast collection pass for the external 60-second scheduler.

    Admin-token protected by the global middleware. Overlap guard: only one
    collection job at a time (409 when busy); a job stuck 'running' for over
    60 minutes is marked failed first so a dead worker cannot block collection.
    Runs the hot path only (run_maintenance=False) so the pass fits inside the
    serverless function duration. Never disables publishers - failures are
    recorded in source_health with a bounded backoff cooldown.
    """
    from poller import finish_ingestion_job, poll_once

    started = time.monotonic()
    with db_connection() as conn:
        ensure_ingestion_jobs(conn)
        ensure_source_health(conn)
        conn.execute(
            "UPDATE ingestion_jobs SET status = 'failed', completed_at = datetime('now'), "
            "error_details = 'stale running job marked failed by collect endpoint' "
            "WHERE status = 'running' AND started_at <= datetime('now', '-60 minutes')"
        )
        busy = conn.execute(
            "SELECT id FROM ingestion_jobs WHERE status = 'running' "
            "AND started_at > datetime('now', '-10 minutes') LIMIT 1"
        ).fetchone()
        if busy:
            conn.commit()
            raise HTTPException(status_code=409, detail=f"collection already running (job {busy[0]})")
        job_id = conn.execute(
            "INSERT INTO ingestion_jobs (started_at, status) VALUES (datetime('now'), 'running') RETURNING id"
        ).fetchone()[0]
        conn.commit()
    try:
        stats = poll_once(job_id=job_id, run_maintenance=False) or {}
    except Exception as exc:
        with db_connection() as conn:
            finish_ingestion_job(conn, job_id, status_override="failed", error_details=str(exc)[:500])
        raise HTTPException(status_code=500, detail=str(exc)[:300])
    duration_seconds = round(time.monotonic() - started, 1)
    with db_connection() as conn:
        status = finish_ingestion_job(conn, job_id)
    return {"job_id": job_id, "status": status, "duration_seconds": duration_seconds, **stats}
