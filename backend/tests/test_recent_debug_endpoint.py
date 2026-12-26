"""Contract tests for the read-only recent-story debug endpoint."""
from contextlib import contextmanager
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from main import app
from routers import debug


class RecentDebugEndpointTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT)")
        self.conn.execute(
            """CREATE TABLE stories (
                id INTEGER PRIMARY KEY, headline TEXT, summary_60 TEXT,
                source_url TEXT, source_name TEXT, published_at TEXT,
                category_id INTEGER, image_url TEXT, moderation_status TEXT,
                created_at TEXT, rss_category_slug TEXT,
                glossary_json TEXT, why_it_matters TEXT
            )"""
        )
        self.conn.execute("INSERT INTO categories VALUES (1, 'Markets')")
        self.conn.executemany(
            """INSERT INTO stories VALUES
            (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (1, "Older", "one two three", "https://example.com/1", "Wire A",
                 "2026-12-25 09:00:00", 1, "", "approved", "2026-12-25 10:00:00",
                 "markets-finance", "[]", None),
                (2, "Newer", "four five", "https://example.com/2", "Wire B",
                 "2026-12-26 09:00:00", 1, "https://example.com/image.jpg", "approved",
                 "2026-12-26 10:00:00", "markets-finance",
                 '[{"term":"repo rate","definition":"Central bank lending rate."}]',
                 "Borrowers pay less."),
            ],
        )
        self.conn.commit()
        self.client = TestClient(app, raise_server_exceptions=False)
        self.statements = []
        self.conn.set_trace_callback(self.statements.append)

    def tearDown(self):
        self.conn.close()

    @contextmanager
    def patched_connection(self):
        yield self.conn

    def get(self, query=""):
        with patch.object(debug, "db_connection", self.patched_connection):
            return self.client.get("/api/debug/recent" + query)

    def test_limit_clamps_invalid_and_out_of_range_values(self):
        self.assertEqual(debug._normalise_limit("999"), 50)
        self.assertEqual(debug._normalise_limit("0"), 1)
        self.assertEqual(debug._normalise_limit("-7"), 1)
        self.assertEqual(debug._normalise_limit("invalid"), 20)
        self.assertEqual(len(self.get("?limit=999").json()["stories"]), 2)
        self.assertEqual(self.get("?limit=0").status_code, 200)
        invalid = self.get("?limit=invalid").json()
        self.assertEqual(invalid["stories"][0]["id"], 2)

    def test_newest_first_and_exact_allowlisted_keys(self):
        response = self.get("?limit=20")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        payload = response.json()
        self.assertEqual([row["id"] for row in payload["stories"]], [2, 1])
        self.assertEqual(set(payload), {"generated_at", "stats", "stories"})
        self.assertEqual(
            set(payload["stats"]),
            {"stories_last_24h", "stories_with_glossary_last_24h",
             "stories_with_why_it_matters_last_24h", "last_ingested_at", "total_stories"},
        )
        self.assertEqual(
            set(payload["stories"][0]),
            {"id", "title", "source", "category", "url", "published_at",
             "ingested_at", "summary", "summary_word_count", "glossary",
             "why_it_matters", "has_image"},
        )
        self.assertEqual(payload["stories"][0]["summary_word_count"], 2)
        self.assertTrue(payload["stats"]["last_ingested_at"].endswith("Z"))

    def test_get_runs_only_select_and_pragma_statements(self):
        self.get()
        writes = [
            sql for sql in self.statements
            if sql.lstrip().upper().startswith(
                ("INSERT", "UPDATE", "DELETE", "REPLACE", "CREATE", "ALTER", "DROP")
            )
        ]
        self.assertEqual(writes, [])

    def test_missing_glossary_columns_returns_empty_context(self):
        self.conn.execute("ALTER TABLE stories DROP COLUMN glossary_json")
        self.conn.execute("ALTER TABLE stories DROP COLUMN why_it_matters")
        self.conn.commit()
        payload = self.get().json()
        self.assertEqual(payload["stories"][0]["glossary"], [])
        self.assertIsNone(payload["stories"][0]["why_it_matters"])
        self.assertEqual(payload["stats"]["stories_with_glossary_last_24h"], 0)
        self.assertEqual(payload["stats"]["stories_with_why_it_matters_last_24h"], 0)

    def test_empty_database_returns_zero_stats_and_empty_stories(self):
        self.conn.execute("DELETE FROM stories")
        self.conn.commit()
        payload = self.get().json()
        self.assertEqual(payload["stories"], [])
        self.assertEqual(payload["stats"]["total_stories"], 0)
        self.assertEqual(payload["stats"]["stories_last_24h"], 0)

    def test_unavailable_database_returns_only_generic_error(self):
        @contextmanager
        def broken_connection():
            raise RuntimeError("secret db URL and credentials must not leak")
            yield
        with patch.object(debug, "db_connection", broken_connection):
            response = self.client.get("/api/debug/recent")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"error": "unavailable"})
        self.assertEqual(response.headers["cache-control"], "no-store")


if __name__ == "__main__":
    unittest.main()
