import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_sql(conn, path):
    for statement in Path(path).read_text(encoding="utf-8").split(";"):
        if statement.strip():
            conn.execute(statement)


class CorporatePendingMigrationTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """CREATE TABLE stories (
                id INTEGER PRIMARY KEY,
                headline TEXT,
                rss_category_slug TEXT,
                rss_subcategory_slug TEXT,
                moderation_status TEXT
            )"""
        )
        self.conn.execute(
            """CREATE TABLE story_index_notes (
                story_id INTEGER PRIMARY KEY,
                status TEXT,
                created_at TEXT,
                updated_at TEXT
            )"""
        )
        self.conn.executemany(
            "INSERT INTO stories VALUES (?, ?, 'uncategorized', 'uncategorized', 'rejected')",
            [
                (26345, "Kering CEO's remarks about luxury clients exposes 3 truths"),
                (26351, "Savji Dholakia's nephews gift 12 BMW cars and gold to employees"),
            ],
        )
        self.conn.executemany(
            "INSERT INTO story_index_notes VALUES (?, 'pending', '2026-12-30 10:00:00', '2026-12-30 10:05:00')",
            [(26345,), (26351,)],
        )
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_migration_requeues_and_classifies_two_corporate_stories_once(self):
        path = ROOT / "migrations" / "0007_corporate_pending_reclassification.sql"
        run_sql(self.conn, path)
        rows = self.conn.execute(
            "SELECT id, rss_category_slug, rss_subcategory_slug, moderation_status FROM stories ORDER BY id"
        ).fetchall()
        self.assertTrue(all(row["rss_category_slug"] == "business-economy" for row in rows))
        self.assertTrue(all(row["rss_subcategory_slug"] == "corporate-business" for row in rows))
        self.assertTrue(all(row["moderation_status"] == "pending" for row in rows))
        updated = self.conn.execute(
            "SELECT updated_at FROM story_index_notes ORDER BY story_id"
        ).fetchall()
        self.assertTrue(all(row["updated_at"] == "2000-01-01 00:00:00" for row in updated))
        run_sql(self.conn, path)
        updated_again = self.conn.execute(
            "SELECT updated_at FROM story_index_notes ORDER BY story_id"
        ).fetchall()
        self.assertEqual([row["updated_at"] for row in updated_again], ["2000-01-01 00:00:00"] * 2)

    def test_rollback_restores_uncategorized_state(self):
        run_sql(self.conn, ROOT / "migrations" / "0007_corporate_pending_reclassification.sql")
        run_sql(self.conn, ROOT / "migrations" / "rollback_0007_corporate_pending_reclassification.sql")
        rows = self.conn.execute(
            "SELECT rss_category_slug, rss_subcategory_slug FROM stories ORDER BY id"
        ).fetchall()
        self.assertTrue(all(row["rss_category_slug"] == "uncategorized" for row in rows))
        self.assertTrue(all(row["rss_subcategory_slug"] == "uncategorized" for row in rows))


if __name__ == "__main__":
    unittest.main()
