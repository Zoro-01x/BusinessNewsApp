"""Stage 1 collection: per-publisher backoff, cooldown gating, health rows.

Guards the one-minute collection work:
- backoff_seconds grows exponentially, is jittered, and stays bounded.
- _retry_due only lets a publisher through once its cooldown has passed.
- record_source_health never disables a publisher: failures increment the
  streak and set next_retry_at; success resets both.
- _parse_retry_after honours plain-integer Retry-After headers.
"""

import sqlite3
import sys
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from database import ensure_source_health  # noqa: E402
from ingestion import _parse_retry_after  # noqa: E402
from poller import _retry_due, backoff_seconds, record_source_health  # noqa: E402


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_source_health(conn)
    return conn


class BackoffTests(unittest.TestCase):
    def test_backoff_grows_exponentially(self):
        self.assertGreaterEqual(backoff_seconds(3, base=60, cap=1800), 192)
        self.assertGreaterEqual(backoff_seconds(4, base=60, cap=1800), 384)

    def test_backoff_is_bounded(self):
        for failures in range(1, 30):
            value = backoff_seconds(failures)
            self.assertGreaterEqual(value, 30)
            self.assertLessEqual(value, 1800)

    def test_backoff_jitters_within_range(self):
        values = {backoff_seconds(1) for _ in range(50)}
        self.assertGreater(len(values), 1)  # jitter is real
        for value in values:
            self.assertGreaterEqual(value, 48)  # 60 * 0.8
            self.assertLessEqual(value, 72)  # 60 * 1.2


class RetryDueTests(unittest.TestCase):
    def test_no_cooldown_is_due(self):
        self.assertTrue(_retry_due(None, "2026-12-19 10:00:00"))

    def test_past_cooldown_is_due(self):
        self.assertTrue(_retry_due("2026-12-19 09:59:00", "2026-12-19 10:00:00"))

    def test_future_cooldown_is_not_due(self):
        self.assertFalse(_retry_due("2026-12-19 10:01:00", "2026-12-19 10:00:00"))


class SourceHealthTests(unittest.TestCase):
    def test_failure_increments_and_sets_cooldown(self):
        conn = _conn()
        failures, next_retry = record_source_health(conn, 1, ok=False, error="HTTP 500")
        self.assertEqual(failures, 1)
        self.assertIsNotNone(next_retry)
        row = conn.execute("SELECT * FROM source_health WHERE source_id = 1").fetchone()
        self.assertEqual(row["consecutive_failures"], 1)
        self.assertEqual(row["last_error"], "HTTP 500")
        self.assertIsNotNone(row["next_retry_at"])
        self.assertIsNone(row["last_success"])

    def test_success_resets_streak(self):
        conn = _conn()
        record_source_health(conn, 1, ok=False, error="boom")
        record_source_health(conn, 1, ok=False, error="boom")
        failures, next_retry = record_source_health(conn, 1, ok=True)
        self.assertEqual(failures, 0)
        self.assertIsNone(next_retry)
        row = conn.execute("SELECT * FROM source_health WHERE source_id = 1").fetchone()
        self.assertEqual(row["consecutive_failures"], 0)
        self.assertIsNone(row["next_retry_at"])
        self.assertIsNone(row["last_error"])
        self.assertIsNotNone(row["last_success"])

    def test_source_never_disabled_after_many_failures(self):
        conn = _conn()
        for _ in range(10):
            record_source_health(conn, 7, ok=False, error="dead")
        row = conn.execute(
            "SELECT consecutive_failures, next_retry_at FROM source_health WHERE source_id = 7"
        ).fetchone()
        self.assertEqual(row["consecutive_failures"], 10)
        self.assertIsNotNone(row["next_retry_at"])


class RetryAfterTests(unittest.TestCase):
    def test_plain_integer(self):
        self.assertEqual(_parse_retry_after("120"), 120)

    def test_missing_or_non_numeric(self):
        self.assertIsNone(_parse_retry_after(None))
        self.assertIsNone(_parse_retry_after(""))
        self.assertIsNone(_parse_retry_after("Wed, 21 Oct 2026 07:28:00 GMT"))


if __name__ == "__main__":
    unittest.main()
