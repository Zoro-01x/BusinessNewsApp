"""Bounded Turso deduplication regression and query-budget proof."""

import sqlite3
import sys
import time
import unittest
import contextlib
import io
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT.parent / "scripts"))

from ingestion import is_duplicate, normalized_link_hash, load_reference_data, _cross_source_duplicate
import cloud_ingest
import database


class CountingRow:
    def __init__(self, row, owner):
        self.row = row
        self.owner = owner

    def __getitem__(self, key):
        return self.row[key]

    def __iter__(self):
        return iter(self.row)


class CountingResult:
    def __init__(self, cursor, owner):
        self.cursor = cursor
        self.owner = owner

    def fetchone(self):
        row = self.cursor.fetchone()
        if row is not None:
            self.owner.rows_returned += 1
        return CountingRow(row, self.owner) if row is not None else None

    def fetchall(self):
        rows = self.cursor.fetchall()
        self.owner.rows_returned += len(rows)
        return [CountingRow(row, self.owner) for row in rows]


class CountingConnection:
    def __init__(self, conn):
        self.conn = conn
        self.rows_returned = 0
        self.selects = []

    def execute(self, sql, params=()):
        if sql.lstrip().upper().startswith("SELECT"):
            self.selects.append(sql)
        return CountingResult(self.conn.execute(sql, params), self)


class TursoDedupBudgetTests(unittest.TestCase):
    def setUp(self):
        self.raw = sqlite3.connect(":memory:")
        self.raw.row_factory = sqlite3.Row
        self.raw.executescript("""
            CREATE TABLE stories (
                id INTEGER PRIMARY KEY,
                source_url TEXT UNIQUE NOT NULL,
                source_name TEXT,
                headline TEXT,
                published_at TEXT,
                author TEXT,
                image_url TEXT,
                image_source TEXT,
                image_fetched_at TEXT,
                content TEXT,
                summary_60 TEXT
            );
            CREATE TABLE story_dedup (
                id INTEGER PRIMARY KEY,
                story_id INTEGER NOT NULL,
                source_url_hash TEXT UNIQUE NOT NULL,
                title_hash TEXT UNIQUE NOT NULL
            );
            CREATE INDEX idx_dedup_url_hash ON story_dedup(source_url_hash);
            CREATE INDEX idx_dedup_title_hash ON story_dedup(title_hash);
        """)
        for i in range(6540):
            url = f"https://archive.example/story/{i}"
            headline = f"Archived headline {i}"
            self.raw.execute(
                "INSERT INTO stories(id, source_url, source_name, headline, published_at) VALUES (?, ?, ?, ?, ?)",
                (i + 1, url, "Archive", headline, "2026-12-24 09:00:00"),
            )
            self.raw.execute(
                "INSERT INTO story_dedup(story_id, source_url_hash, title_hash) VALUES (?, ?, ?)",
                (i + 1, normalized_link_hash(url), __import__("hashlib").sha256(headline.encode()).hexdigest()),
            )
        self.raw.commit()
        self.conn = CountingConnection(self.raw)

    def tearDown(self):
        self.raw.close()

    def test_fifty_candidates_read_under_500_rows_and_under_five_seconds(self):
        started = time.perf_counter()
        for i in range(50):
            url = f"https://new.example/candidate/{i}"
            title = f"Fresh candidate headline {i}"
            self.assertFalse(is_duplicate(
                self.conn, normalized_link_hash(url), title=title,
                source_name="Fresh Source", source_url=url,
            ))
            self.assertIsNone(_cross_source_duplicate(
                self.conn, title, "Fresh Source", "2026-12-24 10:00:00"
            ))
        elapsed = time.perf_counter() - started
        self.assertLessEqual(self.conn.rows_returned, 500)
        self.assertLess(elapsed, 5.0)
        self.assertEqual(len(self.conn.selects), 200)
        self.assertFalse(any("SELECT SOURCE_URL FROM STORIES" in q.upper() for q in self.conn.selects))

    def test_exact_url_and_normalized_url_hash_are_detected(self):
        exact = "https://archive.example/story/1"
        self.assertTrue(is_duplicate(
            self.conn, normalized_link_hash(exact), source_url=exact
        ))
        self.assertTrue(is_duplicate(
            self.conn, normalized_link_hash(exact)
        ))

    def test_headline_hash_uses_indexed_dedup_table(self):
        title = "Archived headline 2"
        self.assertTrue(is_duplicate(
            self.conn, normalized_link_hash("https://new.example/x"),
            title=title, source_name="Archive",
        ))


    def test_reference_data_is_loaded_in_three_bounded_queries(self):
        class Result:
            def __init__(self, rows):
                self.rows = rows
            def fetchall(self):
                return self.rows
        class FakeConnection:
            def __init__(self):
                self.queries = []
            def execute(self, sql):
                self.queries.append(sql)
                if "FROM categories" in sql:
                    return Result([{"id": 1, "slug": "markets"}])
                if "FROM industries" in sql:
                    return Result([{"id": 2, "slug": "credit"}])
                return Result([{"id": 3, "slug": "economy"}])
        fake = FakeConnection()
        data = load_reference_data(fake)
        self.assertEqual(len(fake.queries), 3)
        self.assertEqual(data["categories"]["markets"], 1)
        self.assertEqual(data["industries"]["credit"], 2)
        self.assertEqual(data["impact_dimensions"]["economy"], 3)

    def test_turso_capacity_during_source_seed_fails_with_metric_not_traceback(self):
        output = io.StringIO()
        with (
            patch.object(cloud_ingest, "USE_TURSO", True),
            patch.object(cloud_ingest, "seed_sources_from_file",
                         side_effect=RuntimeError("Server database capacity temporarily exceeded")),
            contextlib.redirect_stdout(output),
        ):
            code = cloud_ingest.main()
        self.assertEqual(code, 1)
        text = output.getvalue()
        self.assertIn('"ingestion_setup_error":"turso_capacity"', text)
        self.assertIn('"ingestion_setup_failed":1', text)
        self.assertNotIn("Traceback", text)

    def test_legacy_dedup_backfill_is_bounded_to_200_rows_per_run(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.executescript("""
            CREATE TABLE stories(id INTEGER PRIMARY KEY, source_url TEXT, headline TEXT);
            CREATE TABLE story_dedup(
                id INTEGER PRIMARY KEY, story_id INTEGER NOT NULL,
                source_url_hash TEXT UNIQUE NOT NULL, title_hash TEXT UNIQUE NOT NULL
            );
        """)
        for i in range(6540):
            conn.execute(
                "INSERT INTO stories(id, source_url, headline) VALUES (?, ?, ?)",
                (i + 1, f"https://legacy.example/{i}", f"Legacy headline {i}"),
            )
        conn.commit()
        rows = database.ensure_story_dedup_backfill(conn, batch_size=200)
        self.assertEqual(rows, 200)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM story_dedup").fetchone()[0], 200)
        state = conn.execute(
            "SELECT last_id, complete FROM ingestion_migrations WHERE name = ?",
            ("story_dedup_backfill_v1",),
        ).fetchone()
        self.assertEqual(state[0], 6341)
        self.assertEqual(state[1], 0)
        conn.close()

    def test_query_plan_uses_dedup_indexes(self):
        url_plan = " ".join(str(row[3]) for row in self.raw.execute(
            "EXPLAIN QUERY PLAN SELECT id FROM story_dedup WHERE source_url_hash = ?",
            ("x",),
        ).fetchall())
        title_plan = " ".join(str(row[3]) for row in self.raw.execute(
            "EXPLAIN QUERY PLAN SELECT id FROM story_dedup WHERE title_hash = ?",
            ("x",),
        ).fetchall())
        self.assertIn("INDEX", url_plan.upper())
        self.assertIn("INDEX", title_plan.upper())
        self.assertNotIn("SCAN story_dedup", url_plan)
        self.assertNotIn("SCAN story_dedup", title_plan)


if __name__ == "__main__":
    unittest.main()
