"""Unit tests for 15-day story retention (prune_old_stories).

Run from the backend directory:  python -m unittest discover -s tests -v
"""

import sqlite3
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ingestion import prune_old_stories  # noqa: E402

NOW = datetime(2026, 12, 12, 12, 0, 0)


class PruneOldStoriesTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            "CREATE TABLE stories (id INTEGER PRIMARY KEY, headline TEXT, "
            "published_at TEXT, created_at TEXT)"
        )
        self.conn.execute(
            "CREATE TABLE story_dedup (story_id INTEGER, source_url_hash TEXT, title_hash TEXT)"
        )
        rows = [
            # id, published_at, created_at -- expected outcome at 15d from NOW
            (1, "2026-12-11 10:00:00", "2026-12-11 10:00:00"),  # recent -> keep
            (2, "2026-11-20 10:00:00", "2026-11-20 10:00:00"),  # 22d old -> delete
            (3, "Wed, 05 Nov 2026 10:00:00 GMT", ""),           # RFC date, old -> delete
            (4, "", "2026-11-01 09:00:00"),                     # falls back to created_at -> delete
            (5, "", ""),                                        # no parsable date -> keep
            (6, "2026-11-27 12:00:00", "2026-11-27 12:00:00"),  # exactly 15d -> keep (not < cutoff)
        ]
        self.conn.executemany(
            "INSERT INTO stories (id, headline, published_at, created_at) VALUES (?, 'h', ?, ?)",
            rows,
        )
        self.conn.execute("INSERT INTO story_dedup (story_id) VALUES (2)")
        self.conn.execute("INSERT INTO story_dedup (story_id) VALUES (1)")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_prunes_only_stories_older_than_retention(self):
        removed = prune_old_stories(self.conn, retention_days=15, now=NOW)
        self.assertEqual(removed, 3)
        remaining = [r[0] for r in self.conn.execute("SELECT id FROM stories ORDER BY id")]
        self.assertEqual(remaining, [1, 5, 6])

    def test_child_rows_are_removed_with_story(self):
        prune_old_stories(self.conn, retention_days=15, now=NOW)
        remaining = [r[0] for r in self.conn.execute("SELECT story_id FROM story_dedup ORDER BY story_id")]
        self.assertEqual(remaining, [1])

    def test_no_prune_when_nothing_is_old_enough(self):
        removed = prune_old_stories(self.conn, retention_days=3650, now=NOW)
        self.assertEqual(removed, 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM stories").fetchone()[0], 6)


if __name__ == "__main__":
    unittest.main()
