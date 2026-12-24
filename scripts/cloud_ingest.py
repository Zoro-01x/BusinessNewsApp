"""One scheduled general-news ingestion pass (used by GitHub Actions).

Runs the existing poller core once against the configured DB (Turso in
production, local SQLite otherwise), records one job-level row per pass in
ingestion_jobs, and prints run statistics. Exits non-zero only if the pass
itself crashes outside per-source handling.
"""

import json
import sys
import time
from pathlib import Path

_PROCESS_STARTED = time.perf_counter()
_PHASE_MS = {"process_start": 0}

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from database import USE_TURSO, db_connection, ensure_ingestion_jobs, init_app_db, seed_sources_from_file  # noqa: E402
from poller import poll_once  # noqa: E402

_PHASE_MS["imports_done"] = int((time.perf_counter() - _PROCESS_STARTED) * 1000)


def _mark_phase(name: str) -> None:
    _PHASE_MS[name] = int((time.perf_counter() - _PROCESS_STARTED) * 1000)


def _emit_phase_log() -> None:
    _mark_phase("process_exit")
    ordered = (
        "process_start", "imports_done", "db_connected", "schema_init_done",
        "sources_selected", "ingestion_pass_start", "ingestion_pass_end",
        "upgrade_phase_start", "upgrade_phase_end", "process_exit",
    )
    phases = {name: _PHASE_MS.get(name) for name in ordered}
    print(_phase_log_line(phases))


def _phase_log_line(phases: dict) -> str:
    """Format the single structured phase-timing record."""
    return "INGESTION_PHASE_TIMING " + json.dumps(
        {"phase_ms": phases}, sort_keys=True, separators=(",", ":")
    )


def _create_job(conn):
    """Insert a job and return its ID using SQLite/Turso RETURNING semantics."""
    row = conn.execute(
        "INSERT INTO ingestion_jobs (started_at, status) VALUES (datetime('now'), 'running') RETURNING id"
    ).fetchone()
    if row is None:
        raise RuntimeError("Could not create ingestion job row")
    return row[0]


def _finish_job(conn, job_id, status_override=None, error_details=None) -> str:
    """Finalize an ingestion_jobs row from ITS per-feed runs (job_id only, never timestamps)."""
    agg = conn.execute(
        "SELECT COALESCE(SUM(articles_found), 0), COALESCE(SUM(articles_processed), 0), "
        "COALESCE(SUM(errors_count), 0), "
        "COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0), "
        "COALESCE(SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END), 0), "
        "COALESCE(SUM(CASE WHEN status = 'running' THEN 1 ELSE 0 END), 0) "
        "FROM ingestion_runs WHERE job_id = ?",
        (job_id,),
    ).fetchone()
    found, processed, errors, failed_runs, completed_runs, running_runs = (int(v or 0) for v in agg)
    if status_override:
        status = status_override
    elif errors or failed_runs or running_runs:
        status = "partial" if completed_runs else "failed"
    else:
        status = "completed"
    if error_details is None and failed_runs:
        error_details = f"{failed_runs} feed run(s) failed"
    conn.execute(
        "UPDATE ingestion_jobs SET completed_at = datetime('now'), status = ?, "
        "articles_found = ?, articles_processed = ?, errors_count = ?, error_details = ? "
        "WHERE id = ?",
        (status, found, processed, errors, error_details, job_id),
    )
    conn.commit()
    return status


def main() -> int:
    try:
        # The hosted Turso DB is already migrated and seeded; re-running schema
        # init there trips "duplicate column" migrations.
        if not USE_TURSO:
            init_app_db()
        try:
            added_sources = seed_sources_from_file()
            if added_sources:
                print(f"new_sources_added={added_sources}")
            with db_connection() as conn:
                _mark_phase("db_connected")
                dedup_backfill_rows = ensure_ingestion_jobs(conn)
                job_id = _create_job(conn)
                conn.commit()
            _mark_phase("schema_init_done")
            print("DEDUP_MIGRATION_METRICS " + json.dumps({
                "dedup_backfill_rows": dedup_backfill_rows,
                "dedup_backfill_batch_limit": 200,
            }, sort_keys=True, separators=(",", ":")))
        except Exception as exc:
            message = str(exc).lower()
            capacity = any(token in message for token in ("capacity", "resource exhausted", "too many rows"))
            error_code = "turso_capacity" if capacity else "ingestion_setup_failed"
            print("INGESTION_METRICS " + json.dumps({
                "ingestion_setup_failed": 1,
                "ingestion_setup_error": error_code,
                "ingestion_started": 0,
            }, sort_keys=True, separators=(",", ":")))
            print(f"INGESTION_ABORTED error={error_code} exception={type(exc).__name__}")
            return 1
        _mark_phase("ingestion_pass_start")
        try:
            metrics = poll_once(job_id=job_id, run_maintenance=False, phase_timings=_PHASE_MS,
                                process_started_at=_PROCESS_STARTED)
            print("INGESTION_METRICS " + json.dumps(metrics, sort_keys=True, separators=(",", ":")))
        except Exception as exc:
            with db_connection() as conn:
                _finish_job(conn, job_id, status_override="failed", error_details=str(exc)[:500])
            raise
        with db_connection() as conn:
            job_status = _finish_job(conn, job_id)
        print(f"ingestion_job={job_id} status={job_status}")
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
    finally:
        _emit_phase_log()


if __name__ == "__main__":
    raise SystemExit(main())
