"""Regression tests for five-minute source rotation and ingestion guardrails."""
import sqlite3
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
import ingestion
import poller


class SourceRotationTests(unittest.TestCase):
    def test_oldest_due_sources_are_selected_first(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE sources (id INTEGER, name TEXT, rss_url TEXT, enabled INTEGER, last_fetched_at TEXT)")
        conn.executemany("INSERT INTO sources VALUES (?, ?, ?, ?, ?)", [
            (1, "new", "u1", 1, "2026-12-24 10:00:00"),
            (2, "never", "u2", 1, None),
            (3, "old", "u3", 1, "2026-12-23 10:00:00"),
            (4, "disabled", "u4", 0, None),
        ])
        selected = poller._select_due_sources(conn, 2)
        self.assertEqual([row["id"] for row in selected], [2, 3])
        conn.close()

    def test_newest_entry_cap_is_ten(self):
        entries = [{"published": f"2026-12-24T{n:02d}:00:00Z", "title": str(n)} for n in range(1, 13)]
        selected = ingestion._newest_entries(entries, 10)
        self.assertEqual(len(selected), 10)
        self.assertEqual(selected[0]["title"], "12")
        self.assertEqual(selected[-1]["title"], "3")

    def _fixture_db(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE sources (id INTEGER, name TEXT, rss_url TEXT, enabled INTEGER, last_fetched_at TEXT, last_error TEXT)")
        conn.execute("CREATE TABLE categories (id INTEGER, slug TEXT)")
        conn.execute("CREATE TABLE industries (id INTEGER, slug TEXT)")
        conn.execute("CREATE TABLE impact_dimensions (id INTEGER, slug TEXT)")
        conn.executemany("INSERT INTO sources VALUES (?, ?, ?, 1, NULL, NULL)", [
            (n, f"S{n}", f"https://s{n}.invalid/rss") for n in range(1, 6)
        ])
        return conn

    def test_dedup_preload_is_not_used_for_entire_run(self):
        conn = self._fixture_db()
        with patch.object(poller, "db_connection", side_effect=lambda: nullcontext(conn)), \
             patch.object(poller, "_known_normalized_hashes", return_value=({"legacy-a", "legacy-b"}, 2)) as preload, \
             patch.object(poller, "fetch_rss_feed", return_value=object()), \
             patch.object(poller, "ingest_feed", return_value={"articles_found": 1, "articles_processed": 1, "duplicates_skipped": 0, "invalid_skipped": 0}):
            result = poller.poll_once(run_maintenance=False)
        preload.assert_not_called()
        self.assertNotIn("dedup_preload_rows", result)
        conn.close()

    def test_deadline_stops_starting_additional_sources(self):
        conn = self._fixture_db()
        clock = iter([0, 0, 1, 1, 2, 2, 3, 211, 212, 213, 214, 215])
        with patch.object(poller, "db_connection", side_effect=lambda: nullcontext(conn)), \
             patch.object(poller, "_known_normalized_hashes", return_value=(set(), 0)), \
             patch.object(poller.time, "perf_counter", side_effect=lambda: next(clock)), \
             patch.object(poller, "fetch_rss_feed", return_value=object()) as fetch, \
             patch.object(poller, "ingest_feed", return_value={"articles_found": 0, "articles_processed": 0, "duplicates_skipped": 0, "invalid_skipped": 0}):
            result = poller.poll_once(run_maintenance=False)
        self.assertEqual(fetch.call_count, 1)
        self.assertTrue(result["deadline_hit"])
        self.assertEqual(result["sources"], 1)
        conn.close()


if __name__ == "__main__":
    unittest.main()
