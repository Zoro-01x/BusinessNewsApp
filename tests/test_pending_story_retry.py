import sqlite3
import sys
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import poller


class FakeSummaryBudget:
    def summarize(self, headline, content, source_name, source_url, **kwargs):
        return (
            "The company changed its pricing strategy after supplier costs rose, "
            "forcing operators to reconsider margins, customer contracts and "
            "inventory decisions across the business in several markets today. "
            "Executives said the review covers procurement timelines, supplier "
            "payment terms and staffing plans for the coming financial year.",
            {"model_name": "extractive-summarizer-v3", "model_version": "v3", "provider": "extractive"},
        )


class PendingStoryRetryTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """CREATE TABLE stories (
                id INTEGER PRIMARY KEY,
                headline TEXT,
                summary_60 TEXT,
                content TEXT,
                source_url TEXT,
                source_name TEXT,
                rss_category_slug TEXT,
                moderation_status TEXT,
                created_at TEXT
            )"""
        )
        self.conn.execute(
            """CREATE TABLE story_index_notes (
                story_id INTEGER PRIMARY KEY,
                status TEXT,
                publish_after_matchmaker INTEGER,
                created_at TEXT,
                updated_at TEXT
            )"""
        )
        self.conn.execute(
            """CREATE TABLE article_summaries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                story_id INTEGER,
                summary TEXT,
                model_name TEXT,
                model_version TEXT
            )"""
        )
        self.conn.execute(
            """INSERT INTO stories
               VALUES (1, ?, '', ?, 'https://example.com/1', 'Example', 'business-economy', 'pending', '2026-12-30 10:00:00')""",
            ("Business suppliers report rising costs", "Supplier costs rose, forcing operators to reconsider margins, contracts and inventory decisions across the business."),
        )
        self.conn.execute(
            """INSERT INTO story_index_notes VALUES (1, 'pending', 1, '2026-12-30 10:00:00', '2026-12-30 10:00:00')"""
        )
        self.conn.commit()

        @contextmanager
        def fake_db():
            yield self.conn
        self.db_context = fake_db

    def tearDown(self):
        self.conn.close()

    def test_pending_business_story_gets_summary_then_matchmaker_retry(self):
        def store_summary(conn, story_id, summary, model):
            conn.execute("UPDATE stories SET summary_60 = ? WHERE id = ?", (summary, story_id))
            conn.execute(
                "INSERT INTO article_summaries (story_id, summary, model_name, model_version) VALUES (?, ?, ?, ?)",
                (story_id, summary, model.model_name, model.model_version),
            )

        with patch.object(poller, "db_connection", self.db_context):
            with patch.object(poller, "ensure_story_content", return_value="Supplier costs rose, forcing operators to reconsider margins, contracts and inventory decisions across the business."):
                with patch.object(poller, "upsert_story_summary", side_effect=store_summary):
                    with patch.object(poller, "match_story", return_value={"status": "complete", "connections": 1}) as match:
                        result = poller._retry_pending_story_pipeline(
                            FakeSummaryBudget(), time.perf_counter() + 60, limit=3
                        )
        self.assertEqual(result["pending_retry_selected"], 1)
        self.assertEqual(result["pending_retry_summarized"], 1)
        self.assertEqual(result["pending_retry_completed"], 1)
        self.assertEqual(match.call_count, 1)
        self.assertTrue(self.conn.execute("SELECT summary_60 FROM stories WHERE id = 1").fetchone()[0])

    def test_matchmaker_quota_defers_without_rejecting(self):
        from matchmaker import MatchmakerQuotaExhausted

        def store_summary(conn, story_id, summary, model):
            conn.execute("UPDATE stories SET summary_60 = ? WHERE id = ?", (summary, story_id))

        with patch.object(poller, "db_connection", self.db_context):
            with patch.object(poller, "ensure_story_content", return_value="Supplier costs rose, forcing operators to reconsider margins, contracts and inventory decisions across the business."):
                with patch.object(poller, "upsert_story_summary", side_effect=store_summary):
                    with patch.object(poller, "match_story", side_effect=MatchmakerQuotaExhausted("quota")):
                        result = poller._retry_pending_story_pipeline(
                            FakeSummaryBudget(), time.perf_counter() + 60, limit=3
                        )
        self.assertEqual(result["pending_retry_rejected"], 0)
        self.assertEqual(result["pending_retry_failed"], 1)
        status = self.conn.execute("SELECT moderation_status FROM stories WHERE id = 1").fetchone()[0]
        self.assertEqual(status, "pending")

    def test_non_business_pending_story_is_rejected_without_model_call(self):
        self.conn.execute("UPDATE stories SET headline = 'Netflix new series premiere this week', rss_category_slug = 'entertainment' WHERE id = 1")
        self.conn.commit()
        with patch.object(poller, "db_connection", self.db_context):
            with patch.object(poller, "match_story") as match:
                result = poller._retry_pending_story_pipeline(
                    FakeSummaryBudget(), time.perf_counter() + 60, limit=3
                )
        status = self.conn.execute("SELECT moderation_status FROM stories WHERE id = 1").fetchone()[0]
        self.assertEqual(status, "rejected")
        self.assertEqual(result["pending_retry_rejected"], 1)
        match.assert_not_called()

    def test_second_failed_attempt_stops_retrying_story(self):
        self.conn.execute(
            "UPDATE stories SET summary_60 = 'A complete enough business summary for operators to make a decision.' WHERE id = 1"
        )
        self.conn.execute(
            "UPDATE story_index_notes SET updated_at = '2026-12-30 10:05:00' WHERE story_id = 1"
        )
        self.conn.commit()
        with patch.object(poller, "db_connection", self.db_context):
            with patch.object(poller, "match_story", return_value={"status": "model_failed", "connections": 0}):
                result = poller._retry_pending_story_pipeline(
                    FakeSummaryBudget(), time.perf_counter() + 60, limit=3
                )
        status = self.conn.execute("SELECT moderation_status FROM stories WHERE id = 1").fetchone()[0]
        self.assertEqual(status, "rejected")
        self.assertEqual(result["pending_retry_failed"], 1)


if __name__ == "__main__":
    unittest.main()
