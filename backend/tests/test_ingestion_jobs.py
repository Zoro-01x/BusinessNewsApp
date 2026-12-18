"""Job-level ingestion tracking: job_id association and status semantics.

Guards the PR #2 review fixes:
- _finish_job aggregates strictly by job_id (never timestamps), so two
  overlapping jobs with equal timestamps cannot count each other's runs,
  and legacy runs with NULL job_id are never attributed to any job.
- ensure_ingestion_jobs migration is additive and idempotent.
- summarize_ingestion_status: only 'completed' counts as success;
  partial/failed/missing/invalid/stale history is overdue, never healthy.
"""

import importlib.util
import sqlite3
import sys
import unittest
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from database import ensure_ingestion_jobs  # noqa: E402
from routers.system import _parse_db_timestamp, summarize_ingestion_status  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "cloud_ingest", BACKEND.parent / "scripts" / "cloud_ingest.py"
)
cloud_ingest = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cloud_ingest)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return conn


class JobAssociationTests(unittest.TestCase):
    def setUp(self):
        self.conn = _conn()
        self.conn.execute(
            "CREATE TABLE ingestion_jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "started_at TEXT NOT NULL, completed_at TEXT, status TEXT NOT NULL, "
            "articles_found INTEGER DEFAULT 0, articles_processed INTEGER DEFAULT 0, "
            "errors_count INTEGER DEFAULT 0, error_details TEXT)"
        )
        self.conn.execute(
            "CREATE TABLE ingestion_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "source_id INTEGER, job_id INTEGER, started_at TEXT, "
            "articles_found INTEGER DEFAULT 0, articles_processed INTEGER DEFAULT 0, "
            "errors_count INTEGER DEFAULT 0, error_details TEXT, status TEXT)"
        )

    def _job(self, started):
        cur = self.conn.execute(
            "INSERT INTO ingestion_jobs (started_at, status) VALUES (?, 'running')", (started,)
        )
        return cur.lastrowid

    def _run(self, job_id, started, found, processed, errors, status):
        self.conn.execute(
            "INSERT INTO ingestion_runs (job_id, started_at, articles_found, "
            "articles_processed, errors_count, status) VALUES (?, ?, ?, ?, ?, ?)",
            (job_id, started, found, processed, errors, status),
        )

    def _finish_row(self, job_id):
        return self.conn.execute(
            "SELECT status, articles_found, articles_processed, errors_count, completed_at "
            "FROM ingestion_jobs WHERE id = ?",
            (job_id,),
        ).fetchone()

    def test_job_creation_returns_database_id_without_cursor_lastrowid(self):
        job_id = cloud_ingest._create_job(self.conn)
        self.assertIsInstance(job_id, int)
        self.assertEqual(self._finish_row(job_id)["status"], "running")

    def test_overlapping_equal_timestamps_do_not_cross_count(self):
        t = "2026-12-17 08:00:00"
        job1, job2 = self._job(t), self._job(t)
        self._run(job1, t, 10, 3, 0, "completed")
        self._run(job2, t, 0, 0, 1, "failed")

        self.assertEqual(cloud_ingest._finish_job(self.conn, job1), "completed")
        self.assertEqual(cloud_ingest._finish_job(self.conn, job2), "failed")

        r1 = self._finish_row(job1)
        self.assertEqual((r1["status"], r1["articles_found"], r1["articles_processed"], r1["errors_count"]),
                         ("completed", 10, 3, 0))
        self.assertTrue(r1["completed_at"])
        r2 = self._finish_row(job2)
        self.assertEqual((r2["status"], r2["articles_found"], r2["articles_processed"], r2["errors_count"]),
                         ("failed", 0, 0, 1))

    def test_partial_when_mixed_runs(self):
        t = "2026-12-17 09:00:00"
        job = self._job(t)
        self._run(job, t, 5, 2, 0, "completed")
        self._run(job, t, 0, 0, 1, "failed")
        self.assertEqual(cloud_ingest._finish_job(self.conn, job), "partial")
        r = self._finish_row(job)
        self.assertEqual((r["articles_found"], r["articles_processed"], r["errors_count"]), (5, 2, 1))

    def test_legacy_null_job_id_runs_never_counted(self):
        t = "2026-12-17 10:00:00"
        job = self._job(t)
        self._run(job, t, 4, 1, 0, "completed")
        self._run(None, t, 999, 999, 0, "completed")  # legacy, NULL job_id
        self._run(None, t, 0, 0, 7, "failed")          # legacy, NULL job_id
        self.assertEqual(cloud_ingest._finish_job(self.conn, job), "completed")
        r = self._finish_row(job)
        self.assertEqual((r["articles_found"], r["articles_processed"], r["errors_count"]), (4, 1, 0))


class EnsureMigrationTests(unittest.TestCase):
    def test_additive_and_idempotent_preserves_legacy_rows(self):
        conn = _conn()
        conn.execute(
            "CREATE TABLE ingestion_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "source_id INTEGER, started_at TEXT, status TEXT)"
        )
        conn.execute(
            "INSERT INTO ingestion_runs (source_id, started_at, status) VALUES (1, '2026-12-01 00:00:00', 'completed')"
        )
        ensure_ingestion_jobs(conn)
        ensure_ingestion_jobs(conn)  # second call must be a no-op

        cols = {r[0] for r in conn.execute("SELECT name FROM pragma_table_info('ingestion_runs')")}
        self.assertIn("job_id", cols)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("ingestion_jobs", tables)
        indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        self.assertIn("idx_ingestion_runs_job_id", indexes)
        row = conn.execute("SELECT job_id FROM ingestion_runs").fetchone()
        self.assertIsNone(row[0])  # legacy row preserved, job_id NULL
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM ingestion_runs").fetchone()[0], 1)


class StatusSummaryTests(unittest.TestCase):
    NOW = datetime(2026, 12, 17, 12, 0, 0)

    @staticmethod
    def _row(started=None, completed=None, status=None):
        return {"started_at": started, "completed_at": completed, "status": status}

    def test_completed_recent_not_overdue(self):
        row = self._row("2026-12-17 11:50:00", "2026-12-17 11:51:00", "completed")
        s = summarize_ingestion_status(row, row, self.NOW)
        self.assertFalse(s["overdue"])
        self.assertEqual(s["next_expected_utc"], "2026-12-17 12:00:00")

    def test_partial_alone_is_not_success(self):
        attempt = self._row("2026-12-17 11:55:00", "2026-12-17 11:56:00", "partial")
        s = summarize_ingestion_status(attempt, None, self.NOW)
        self.assertTrue(s["overdue"])
        self.assertEqual(s["next_expected_utc"], "2026-12-17 12:05:00")

    def test_partial_attempt_with_recent_completed_not_overdue(self):
        attempt = self._row("2026-12-17 11:55:00", "2026-12-17 11:56:00", "partial")
        completed = self._row("2026-12-17 11:35:00", "2026-12-17 11:36:00", "completed")
        s = summarize_ingestion_status(attempt, completed, self.NOW)
        self.assertFalse(s["overdue"])

    def test_failed_only_overdue(self):
        attempt = self._row("2026-12-17 11:55:00", "2026-12-17 11:56:00", "failed")
        s = summarize_ingestion_status(attempt, None, self.NOW)
        self.assertTrue(s["overdue"])

    def test_no_history_overdue_never_healthy(self):
        s = summarize_ingestion_status(None, None, self.NOW)
        self.assertTrue(s["overdue"])
        self.assertIsNone(s["next_expected_utc"])

    def test_stale_history_overdue(self):
        completed = self._row("2026-12-17 09:00:00", "2026-12-17 09:01:00", "completed")
        s = summarize_ingestion_status(completed, completed, self.NOW)
        self.assertTrue(s["overdue"])

    def test_invalid_timestamps(self):
        bad_completed = self._row("2026-12-17 11:50:00", "not-a-date", "completed")
        s = summarize_ingestion_status(bad_completed, bad_completed, self.NOW)
        self.assertTrue(s["overdue"])

        bad_attempt = self._row("garbage", None, "running")
        good_completed = self._row("2026-12-17 11:40:00", "2026-12-17 11:41:00", "completed")
        s2 = summarize_ingestion_status(bad_attempt, good_completed, self.NOW)
        self.assertIsNone(s2["next_expected_utc"])
        self.assertFalse(s2["overdue"])

    def test_parse_helper_missing_and_invalid(self):
        self.assertIsNone(_parse_db_timestamp(None))
        self.assertIsNone(_parse_db_timestamp(""))
        self.assertIsNone(_parse_db_timestamp("2026-13-40 25:61:61"))
        self.assertEqual(_parse_db_timestamp("2026-12-17 08:00:00"), datetime(2026, 12, 17, 8, 0, 0))


if __name__ == "__main__":
    unittest.main()
