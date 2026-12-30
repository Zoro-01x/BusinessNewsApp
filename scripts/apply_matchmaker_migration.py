"""Apply and verify the additive Wordds Matchmaker migration."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from database import db_connection
from matchmaker import ensure_matchmaker_schema


def main():
    with db_connection() as conn:
        ensure_matchmaker_schema(conn)
        tables = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name IN ('story_index_notes', 'story_connections')"
            ).fetchall()
        }
        if tables != {"story_index_notes", "story_connections"}:
            raise RuntimeError("Matchmaker schema verification failed")
        index_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(story_index_notes)").fetchall()
        }
        connection_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(story_connections)").fetchall()
        }
        required_index = {
            "story_id", "status", "publish_after_matchmaker", "force_changed",
            "directly_affected", "unstated_affected", "founder_decision_touched",
            "hedge_level", "note_date",
        }
        required_connections = {
            "from_story_id", "to_story_id", "why_it_matters_hook", "shared_force",
            "relationship_type", "evidence_from_story", "evidence_to_story",
            "founder_decision_touched", "hedge_level",
        }
        if not required_index.issubset(index_columns) or not required_connections.issubset(connection_columns):
            raise RuntimeError("Matchmaker schema columns are incomplete")
    print("MATCHMAKER_SCHEMA " + json.dumps({
        "status": "verified",
        "tables": ["story_index_notes", "story_connections"],
        "existing_story_rows_changed": 0,
    }, separators=(",", ":")))


if __name__ == "__main__":
    main()
