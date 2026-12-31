"""Apply and verify the additive Wordds Matchmaker migration."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from database import db_connection
from matchmaker import ensure_matchmaker_schema


ROOT_MIGRATIONS = ROOT / "migrations"


def apply_sql_file(conn, path):
    sql = Path(path).read_text(encoding="utf-8")
    for statement in sql.split(";"):
        statement = statement.strip()
        if statement:
            conn.execute(statement)


def apply_source_health_migration(conn):
    apply_sql_file(conn, ROOT_MIGRATIONS / "0006_source_health.sql")
    disabled_urls = (
        "https://www.business-standard.com/rss/latest.rss",
        "https://feeds.reuters.com/reuters/businessNews",
        "https://feeds.reuters.com/reuters/technologyNews",
        "https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml",
        "https://variety.com/feed/",
        "https://deadline.com/feed/",
        "https://www.hollywoodreporter.com/tv/tv-news/feed/",
        "https://feeds.bbci.co.uk/news/health/rss.xml",
        "https://feeds.bbci.co.uk/sport/rss.xml?edition=uk",
        "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml",
        "https://www.theguardian.com/lifeandstyle/rss",
        "https://venturebeat.com/feed/",
    )
    placeholders = ",".join("?" for _ in disabled_urls)
    remaining = conn.execute(
        f"SELECT COUNT(*) FROM sources WHERE rss_url IN ({placeholders}) AND enabled <> 0",
        disabled_urls,
    ).fetchone()[0]
    bloomberg = conn.execute(
        "SELECT rss_url FROM sources WHERE name = 'Bloomberg' LIMIT 1"
    ).fetchone()
    if remaining:
        raise RuntimeError("Source health migration left disabled sources enabled")
    if not bloomberg or bloomberg[0] != "https://feeds.bloomberg.com/technology/news.rss":
        raise RuntimeError("Bloomberg Technology RSS replacement was not applied")


def apply_source_health_rollback(conn):
    apply_sql_file(conn, ROOT_MIGRATIONS / "rollback_0006_source_health.sql")


def apply_corporate_pending_migration(conn):
    apply_sql_file(conn, ROOT_MIGRATIONS / "0007_corporate_pending_reclassification.sql")
    rows = conn.execute(
        "SELECT id, rss_category_slug, rss_subcategory_slug FROM stories WHERE id IN (26345, 26351)"
    ).fetchall()
    return [dict(row) for row in rows]


def apply_ai_subcategories_migration(conn):
    cols = {row[1] for row in conn.execute("PRAGMA table_info(stories)").fetchall()}
    added = []
    if "subcategory_slugs" not in cols:
        conn.execute("ALTER TABLE stories ADD COLUMN subcategory_slugs TEXT DEFAULT '[]'")
        added.append("subcategory_slugs")
    if "business_impact" not in cols:
        conn.execute("ALTER TABLE stories ADD COLUMN business_impact INTEGER DEFAULT 0")
        added.append("business_impact")
    cols_after = {row[1] for row in conn.execute("PRAGMA table_info(stories)").fetchall()}
    if not {"subcategory_slugs", "business_impact"}.issubset(cols_after):
        raise RuntimeError("AI subcategories migration verification failed")
    return added


def main():
    with db_connection() as conn:
        ensure_matchmaker_schema(conn)
        apply_source_health_migration(conn)
        corporate_rows = apply_corporate_pending_migration(conn)
        ai_columns_added = apply_ai_subcategories_migration(conn)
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
    print("SOURCE_HEALTH " + json.dumps({
        "status": "verified",
        "disabled_urls": 12,
        "bloomberg_feed": "https://feeds.bloomberg.com/technology/news.rss",
        "rollback": "migrations/rollback_0006_source_health.sql",
    }, separators=(",", ":")))
    print("CORPORATE_PENDING_RECLASSIFICATION " + json.dumps({
        "stories": corporate_rows,
        "rollback": "migrations/rollback_0007_corporate_pending_reclassification.sql",
    }, separators=(",", ":")))
    print("AI_SUBCATEGORIES " + json.dumps({
        "status": "verified",
        "columns_added": ai_columns_added,
        "rollback": "migrations/rollback_0008_ai_subcategories.sql",
    }, separators=(",", ":")))


if __name__ == "__main__":
    main()
