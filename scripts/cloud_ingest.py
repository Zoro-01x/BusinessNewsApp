"""One scheduled general-news ingestion pass (used by GitHub Actions).

Runs the existing poller core once against the configured DB (Turso in
production, local SQLite otherwise), records one job-level row per pass in
ingestion_jobs, and prints run statistics. Exits non-zero only if the pass
itself crashes outside per-source handling.
"""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from database import USE_TURSO, backfill_rss_taxonomy, db_connection, ensure_ingestion_jobs, init_app_db, seed_sources_from_file  # noqa: E402
from poller import backfill_missing_content, backfill_missing_summaries, finish_ingestion_job, poll_once  # noqa: E402


def _create_job(conn):
    """Insert a job and return its ID using SQLite/Turso RETURNING semantics."""
    row = conn.execute(
        "INSERT INTO ingestion_jobs (started_at, status) VALUES (datetime('now'), 'running') RETURNING id"
    ).fetchone()
    if row is None:
        raise RuntimeError("Could not create ingestion job row")
    return row[0]


# Shared with backend.routers.ingestion (the /ingest/collect endpoint);
# kept under the historical name because scripts and tests call _finish_job.
_finish_job = finish_ingestion_job


def main() -> int:
    # The hosted Turso DB is already migrated and seeded; re-running schema
    # init there trips "duplicate column" migrations.
    if not USE_TURSO:
        init_app_db()
    added_sources = seed_sources_from_file()
    if added_sources:
        print(f"new_sources_added={added_sources}")
    with db_connection() as conn:
        ensure_ingestion_jobs(conn)
        job_id = _create_job(conn)
        conn.commit()
    try:
        poll_once(job_id=job_id, run_maintenance=False)
    except Exception as exc:
        with db_connection() as conn:
            _finish_job(conn, job_id, status_override="failed", error_details=str(exc)[:500])
        raise
    # Self-heal older rows whose taxonomy is stale or missing (Sam, 16 Dec:
    # "majority of news is still uncategorized"). Idempotent; only touches
    # rows below the current TAXONOMY_VERSION.
    try:
        with db_connection() as conn:
            backfill_rss_taxonomy(conn)
            conn.commit()
    except Exception as exc:
        print(f"taxonomy backfill skipped: {exc}")
    with db_connection() as conn:
        job_status = _finish_job(conn, job_id)
    print(f"ingestion_job={job_id} status={job_id and job_status}")
    # Maintenance runs AFTER the job closes so collection status/timing stay
    # accurate: full-text extraction + the missing 60-word summary backfill
    # (production has no other maintenance runner - Vercel skips it).
    try:
        filled = backfill_missing_content()
        stored = backfill_missing_summaries()
        print(f"maintenance content_filled={filled} summaries_stored={stored}")
    except Exception as exc:
        print(f"maintenance skipped: {exc}")
    try:
        with db_connection() as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except Exception as exc:
        print(f"wal checkpoint skipped: {exc}")
    with db_connection() as conn:
        row = conn.execute(
            "SELECT COUNT(*), MAX(created_at), MAX(published_at) FROM stories"
        ).fetchone()
        last_run = conn.execute(
            "SELECT started_at, status, articles_found, articles_processed, errors_count "
            "FROM ingestion_runs ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
    print(f"stories={row[0]} max_created={row[1]} max_published={row[2]}")
    print(f"last_ingestion_run={tuple(last_run) if last_run else None}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
