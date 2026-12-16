"""One scheduled general-news ingestion pass (used by GitHub Actions).

Runs the existing poller core once against data/businessnews.db, checkpoints
the WAL so the committed DB file is consistent, and prints run statistics.
Exits non-zero only if the pass itself crashes outside per-source handling.
"""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from database import USE_TURSO, backfill_rss_taxonomy, db_connection, init_app_db  # noqa: E402
from poller import poll_once  # noqa: E402


def main() -> int:
    # The hosted Turso DB is already migrated and seeded; re-running schema
    # init there trips "duplicate column" migrations.
    if not USE_TURSO:
        init_app_db()
    poll_once()
    # Self-heal older rows whose taxonomy is stale or missing (Sam, 16 Dec:
    # "majority of news is still uncategorized"). Idempotent; only touches
    # rows below the current TAXONOMY_VERSION.
    try:
        with db_connection() as conn:
            backfill_rss_taxonomy(conn)
            conn.commit()
    except Exception as exc:
        print(f"taxonomy backfill skipped: {exc}")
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
