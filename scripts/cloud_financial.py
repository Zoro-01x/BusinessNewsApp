"""One financial-news poll pass (used by GitHub Actions every 5 minutes).

Polls NSE/BSE/RBI connectors into financial_events, checkpoints the WAL so
the committed DB file is consistent, and prints per-source status as JSON.
A failed source is reported in its status and never fails the whole run.
"""

import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from database import USE_TURSO, db_connection, init_app_db  # noqa: E402
from financial import poll_all  # noqa: E402


def main() -> int:
    # Hosted Turso DB is already seeded; skip schema init there.
    if not USE_TURSO:
        init_app_db()
    with db_connection() as conn:
        results = poll_all(conn)
    try:
        with db_connection() as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except Exception as exc:
        print(f"wal checkpoint skipped: {exc}")
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
