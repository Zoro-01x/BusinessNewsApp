"""Shadow diff: run identical endpoint queries against Turso and SQLite.

Compares newest-first list ids, category filter, date filter, and search
results. Read-only on both databases. Values printed never include secrets.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from database import DB_PATH, db_connection  # noqa: E402
from turso_conn import TursoConnection  # noqa: E402

QUERIES = {
    "list_ids": (
        "SELECT id FROM stories WHERE moderation_status='approved' "
        "ORDER BY COALESCE(NULLIF(published_at,''), created_at) DESC, id DESC LIMIT 50"
    ),
    "category": (
        "SELECT id FROM stories WHERE moderation_status='approved' "
        "AND rss_category_slug='business-economy' "
        "ORDER BY COALESCE(NULLIF(published_at,''), created_at) DESC LIMIT 30"
    ),
    "date_filter": (
        "SELECT id FROM stories WHERE moderation_status='approved' "
        "AND COALESCE(NULLIF(published_at,''), created_at) >= '2026-12-16 00:00:00' "
        "ORDER BY id DESC LIMIT 30"
    ),
    "sources_used": "SELECT DISTINCT source_name FROM stories WHERE moderation_status='approved' LIMIT 20",
}


def fetch_rows(conn, sql, params=()):
    return [tuple(r) for r in conn.execute(sql, params).fetchall()]


def main() -> int:
    for line in (ROOT / ".env").read_text().splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

    turso = TursoConnection.from_env()
    all_ok = True
    with db_connection() as sqlite_conn:
        for label, sql in QUERIES.items():
            lite_rows = fetch_rows(sqlite_conn, sql)
            turso_rows = fetch_rows(turso, sql)
            match = lite_rows == turso_rows
            all_ok = all_ok and match
            print(f"{label}: sqlite={len(lite_rows)} turso={len(turso_rows)} match={match}")
            if not match:
                only_lite = [r for r in lite_rows if r not in turso_rows][:3]
                only_turso = [r for r in turso_rows if r not in lite_rows][:3]
                print(f"  only_sqlite={only_lite}")
                print(f"  only_turso={only_turso}")

    # Search relevance ordering (word_match SQL on both engines)
    search_sql = (
        "SELECT id, (CASE WHEN lower(headline) REGEXP ? THEN 1 ELSE 0 END "
        "+ CASE WHEN lower(summary_60) REGEXP ? THEN 1 ELSE 0 END) AS score "
        "FROM stories WHERE moderation_status='approved' AND "
        "(lower(headline) REGEXP ? OR lower(summary_60) REGEXP ?) "
        "ORDER BY score DESC, COALESCE(NULLIF(published_at,''), created_at) DESC LIMIT 20"
    )
    pattern = r"(^|[^a-z0-9_])rate($|[^a-z0-9_])"
    with db_connection() as sqlite_conn:
        lite_rows = fetch_rows(sqlite_conn, search_sql, [pattern, pattern, pattern, pattern])
    turso_rows = fetch_rows(turso, search_sql, [pattern, pattern, pattern, pattern])
    match = lite_rows == turso_rows
    all_ok = all_ok and match
    print(f"search_relevance: sqlite={len(lite_rows)} turso={len(turso_rows)} match={match}")
    if not match:
        print(f"  sqlite_ids={[r[0] for r in lite_rows][:10]}")
        print(f"  turso_ids={[r[0] for r in turso_rows][:10]}")

    print(f"SHADOW_DIFF_OK:{all_ok}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
