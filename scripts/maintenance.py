"""Daily, explicitly separated taxonomy and retention maintenance."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from database import USE_TURSO, backfill_rss_taxonomy, db_connection, init_app_db
from ingestion import prune_old_stories
from config import get_section


def main() -> int:
    if not USE_TURSO:
        init_app_db()
    retention_days = max(1, int(get_section("ingestion").get("retention_days", 15)))
    with db_connection() as conn:
        backfill_rss_taxonomy(conn)
        pruned = prune_old_stories(conn, retention_days=retention_days)
        conn.commit()
    print(f"MAINTENANCE_METRICS taxonomy_backfill=completed pruned={pruned} retention_days={retention_days}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
