"""Run the Matchmaker rollback. Use only when explicitly approved."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from database import db_connection


def main():
    with db_connection() as conn:
        conn.execute("DROP TABLE IF EXISTS story_connections")
        conn.execute("DROP TABLE IF EXISTS story_index_notes")
        conn.commit()
    print("MATCHMAKER_ROLLBACK complete")


if __name__ == "__main__":
    main()
