import sqlite3
import unittest

from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from reclassify_legacy_nonbusiness import reclassify_latest_stories, rollback_reclassification


class LegacyReclassificationTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """CREATE TABLE stories (
                id INTEGER PRIMARY KEY,
                headline TEXT,
                rss_category_slug TEXT,
                moderation_status TEXT,
                summary_60 TEXT,
                author TEXT,
                published_at TEXT,
                created_at TEXT
            )"""
        )
        self.conn.executemany(
            """INSERT INTO stories
               (id, headline, rss_category_slug, moderation_status, summary_60, author, published_at, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (1, "They learned the hard way that pushing through burnout doesn't work.", "business-economy", "approved", "A personal burnout recovery essay.", "", "2026-12-30 17:30:00", "2026-12-30 17:31:00"),
                (2, "RBI survey: Banks see vendor concentration as major AI risk", "business-economy", "approved", "RBI survey: Banks see vendor concentration as major AI risk | Today News View Market Dashboard The RBI flags banks' growing dependence on a handful of AI vendors.", "", "2026-12-30 17:20:00", "2026-12-30 17:21:00"),
                (3, "RECLab Prizes: Spanish Films to Track in 2027", "business-economy", "pending", "A film-industry awards story.", "", "2026-12-30 17:10:00", "2026-12-30 17:11:00"),
            ],
        )
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_reclassifies_only_out_of_scope_rows_and_is_idempotent(self):
        result = reclassify_latest_stories(self.conn, 50)
        self.assertEqual(result["scanned"], 3)
        self.assertEqual(result["reclassified"], 2)
        self.assertEqual(result["summaries_cleaned"], 1)
        cleaned_summary = self.conn.execute("SELECT summary_60 FROM stories WHERE id = 2").fetchone()[0]
        self.assertNotIn("Today News View Market Dashboard", cleaned_summary)
        self.assertNotIn("RBI survey: Banks see vendor concentration", cleaned_summary)
        statuses = {
            row["id"]: row["moderation_status"]
            for row in self.conn.execute("SELECT id, moderation_status FROM stories")
        }
        self.assertEqual(statuses, {1: "rejected", 2: "approved", 3: "rejected"})
        second = reclassify_latest_stories(self.conn, 50)
        self.assertEqual(second["reclassified"], 0)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM story_relevance_reclassification_backup").fetchone()[0],
            2,
        )

    def test_rollback_restores_original_statuses(self):
        reclassify_latest_stories(self.conn, 50)
        result = rollback_reclassification(self.conn)
        self.assertEqual(result, {"restored": 2, "backup_rows": 3})
        statuses = {
            row["id"]: row["moderation_status"]
            for row in self.conn.execute("SELECT id, moderation_status FROM stories")
        }
        self.assertEqual(statuses, {1: "approved", 2: "approved", 3: "pending"})
        original_summary = self.conn.execute("SELECT summary_60 FROM stories WHERE id = 2").fetchone()[0]
        self.assertIn("Today News View Market Dashboard", original_summary)
        self.assertIsNone(
            self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='story_relevance_reclassification_backup'"
            ).fetchone()
        )


if __name__ == "__main__":
    unittest.main()
