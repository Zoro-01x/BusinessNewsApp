import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from apply_matchmaker_migration import apply_source_health_migration, apply_source_health_rollback


class SourceHealthMigrationTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute(
            "CREATE TABLE sources (id INTEGER PRIMARY KEY, name TEXT, rss_url TEXT, enabled INTEGER)"
        )
        urls = [
            ("Business Standard", "https://www.business-standard.com/rss/latest.rss"),
            ("Reuters", "https://feeds.reuters.com/reuters/businessNews"),
            ("Reuters", "https://feeds.reuters.com/reuters/technologyNews"),
            ("BBC Entertainment", "https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml"),
            ("Variety", "https://variety.com/feed/"),
            ("Deadline", "https://deadline.com/feed/"),
            ("The Hollywood Reporter", "https://www.hollywoodreporter.com/tv/tv-news/feed/"),
            ("BBC Health", "https://feeds.bbci.co.uk/news/health/rss.xml"),
            ("BBC Sport", "https://feeds.bbci.co.uk/sport/rss.xml?edition=uk"),
            ("BBC Science & Environment", "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml"),
            ("The Guardian Lifestyle", "https://www.theguardian.com/lifeandstyle/rss"),
            ("Bloomberg", "https://feeds.bloomberg.com/bloomberg/technology"),
            ("Livemint", "https://www.livemint.com/rss/news"),
        ]
        self.conn.executemany(
            "INSERT INTO sources (name, rss_url, enabled) VALUES (?, ?, 1)", urls
        )
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_migration_disables_bad_sources_and_updates_bloomberg(self):
        apply_source_health_migration(self.conn)
        disabled = self.conn.execute(
            "SELECT COUNT(*) FROM sources WHERE enabled = 0"
        ).fetchone()[0]
        bloomberg = self.conn.execute(
            "SELECT rss_url FROM sources WHERE name = 'Bloomberg'"
        ).fetchone()[0]
        self.assertEqual(disabled, 11)
        self.assertEqual(bloomberg, "https://feeds.bloomberg.com/technology/news.rss")

    def test_rollback_restores_prior_source_configuration(self):
        apply_source_health_migration(self.conn)
        apply_source_health_rollback(self.conn)
        enabled = self.conn.execute(
            "SELECT COUNT(*) FROM sources WHERE enabled = 1"
        ).fetchone()[0]
        bloomberg = self.conn.execute(
            "SELECT rss_url FROM sources WHERE name = 'Bloomberg'"
        ).fetchone()[0]
        self.assertEqual(enabled, 13)
        self.assertEqual(bloomberg, "https://feeds.bloomberg.com/bloomberg/technology")


if __name__ == "__main__":
    unittest.main()
