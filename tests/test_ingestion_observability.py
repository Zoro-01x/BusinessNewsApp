"""Regression tests for ingestion observability and safe maintenance dispatch."""

import importlib
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

import poller
from llm_summarization import PROVIDERS, SummaryRunBudget
import requests
import maintenance


class FakeClock:
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class IngestionObservabilityTests(unittest.TestCase):
    def test_reconciliation_sums_all_found_entries(self):
        self.assertTrue(poller._reconciliation_is_valid(70, 20, 50, 38, 2, 10, 0))
        self.assertFalse(poller._reconciliation_is_valid(70, 20, 50, 38, 2, 9, 0))
        self.assertFalse(poller._reconciliation_is_valid(70, 19, 50, 38, 2, 10, 0))

    def test_llm_elapsed_counts_provider_calls_not_article_fetch(self):
        clock = FakeClock()
        article = " ".join(["business"] * 130)
        summary = (
            "The company announced a major expansion across several regional markets. "
            "The investment will support new facilities, strengthen supply networks, "
            "and create additional jobs. Executives said the plan responds to rising "
            "customer demand and changing competition. The project will proceed in "
            "stages, with further operational details expected after regulatory review. The company expects implementation to begin early next year."
        )

        def fetch_article(_url):
            clock.advance(5)
            return article

        def call_provider(*_args):
            clock.advance(2)
            return summary

        budget = SummaryRunBudget(
            env={"GROQ_API_KEY": "test-key"},
            clock=clock,
            call_provider=call_provider,
            article_fetcher=fetch_article,
        )
        output, _metadata = budget.summarize(
            "A different headline", "short RSS text", "Test Source", "https://example.test/story"
        )
        metrics = budget.metrics()
        self.assertTrue(output)
        self.assertEqual(metrics["llm_elapsed_ms"], 2000)
        self.assertEqual(metrics["llm_attempted"], 1)



class LLMProviderDiagnosticsTests(unittest.TestCase):
    def test_provider_http_failures_are_sanitized_and_fall_back(self):
        article = " ".join(["PROMPT_SENTINEL"] * 130)
        secret = "test-secret-value-never-log"
        for provider in PROVIDERS:
            for status in (401, 404, 429):
                with self.subTest(provider=provider["name"], status=status):
                    response = unittest.mock.Mock()
                    response.status_code = status
                    response.json.return_value = {
                        "error": {
                            "code": f"HTTP_{status}",
                            "type": "provider_error",
                            "message": f"Request rejected key={secret} prompt={article}",
                        }
                    }
                    error = requests.HTTPError("provider request failed", response=response)

                    def fail_provider(*_args, _error=error):
                        raise _error

                    budget = SummaryRunBudget(
                        env={provider["env"]: secret, **({provider["account_env"]: "test-account"} if provider.get("account_env") else {})},
                        call_provider=fail_provider,
                        article_fetcher=lambda _url: "",
                    )
                    with self.assertLogs("businessnewsapp.llm", level="WARNING") as captured:
                        summary, metadata = budget.summarize(
                            "Sensitive title sentinel", article, "Test Source"
                        )
                    log_text = "\\n".join(captured.output)
                    self.assertEqual(metadata["provider"], "extractive")
                    self.assertEqual(budget.metrics()["llm_fallback_extractive"], 1)
                    self.assertIn(f"provider={provider['name']}", log_text)
                    self.assertIn(f"status={status}", log_text)
                    self.assertIn(f"error_code=HTTP_{status}", log_text)
                    self.assertIn("error_type=provider_error", log_text)
                    self.assertIn("attempt=1", log_text)
                    self.assertNotIn(secret, log_text)
                    self.assertNotIn("PROMPT_SENTINEL", log_text)
                    self.assertNotIn("Sensitive title sentinel", log_text)
                    self.assertEqual(budget.metrics()["llm_provider_errors"], {provider["name"]: 1})

    def test_startup_logs_provider_configuration_without_secret_values(self):
        with self.assertLogs("businessnewsapp.llm", level="INFO") as captured:
            SummaryRunBudget(env={"GROQ_API_KEY": "secret-value"})
        log_text = "\\n".join(captured.output)
        self.assertIn("provider=groq configured=True", log_text)
        self.assertIn("provider=cloudflare configured=False", log_text)
        self.assertIn("provider=openrouter configured=False", log_text)
        self.assertNotIn("secret-value", log_text)


class MaintenanceModeTests(unittest.TestCase):
    def test_summaries_only_skips_taxonomy_and_retention(self):
        with (
            patch.object(maintenance, "USE_TURSO", True),
            patch.object(maintenance, "upgrade_extractive_summaries", return_value={"upgraded": 1}) as upgrade,
            patch.object(maintenance, "backfill_rss_taxonomy") as taxonomy,
            patch.object(maintenance, "prune_old_stories") as prune,
            patch.object(maintenance, "db_connection") as connection,
        ):
            self.assertEqual(maintenance.main("summaries-only"), 0)
        upgrade.assert_called_once_with(limit=15)
        taxonomy.assert_not_called()
        prune.assert_not_called()
        connection.assert_not_called()

    def test_full_mode_keeps_existing_maintenance_operations(self):
        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def commit(self):
                pass

        with (
            patch.object(maintenance, "USE_TURSO", True),
            patch.object(maintenance, "get_section", return_value={"retention_days": 15}),
            patch.object(maintenance, "db_connection", return_value=FakeConnection()),
            patch.object(maintenance, "backfill_rss_taxonomy") as taxonomy,
            patch.object(maintenance, "prune_old_stories", return_value=3) as prune,
            patch.object(maintenance, "upgrade_extractive_summaries", return_value={"upgraded": 0}) as upgrade,
        ):
            self.assertEqual(maintenance.main("full"), 0)
        taxonomy.assert_called_once()
        prune.assert_called_once()
        upgrade.assert_called_once_with(limit=15)



class AutomaticSummaryUpgradeTests(unittest.TestCase):
    class ConnectionContext:
        def __init__(self, connection):
            self.connection = connection
        def __enter__(self):
            return self.connection
        def __exit__(self, *_args):
            return False

    @staticmethod
    def _summary():
        return ("Business leaders announced a major expansion across regional markets. "
                "The investment will support new facilities, strengthen supply networks, "
                "and create additional jobs. Executives said the plan responds to rising "
                "customer demand and changing competition. The project will proceed in "
                "stages, with further operational details expected after regulatory review. "
                "The company expects implementation to begin early next year.")

    @staticmethod
    def _row():
        return {"id": 42, "headline": "A separate headline", "content": "Source article facts " * 80,
                "source_url": "https://example.test/story", "source_name": "Test Source"}

    def test_exhausted_budget_skips_upgrade_query(self):
        budget = unittest.mock.Mock()
        budget.can_attempt.return_value = False
        with patch.object(poller, "db_connection") as connection:
            metrics = poller._upgrade_extractive_summaries(budget, 100.0)
        self.assertEqual(metrics, {"upgrade_selected": 0, "upgrade_ok": 0, "upgrade_failed": 0})
        connection.assert_not_called()

    def test_success_replaces_extractive_summary(self):
        budget = unittest.mock.Mock()
        budget.can_attempt.return_value = True
        budget.summarize.return_value = (self._summary(), {
            "provider": "groq", "model_name": "openai/gpt-oss-20b", "model_version": "groq"
        })
        connection = unittest.mock.Mock()
        connection.execute.return_value.fetchall.return_value = [self._row()]
        with (patch.object(poller, "db_connection", return_value=self.ConnectionContext(connection)),
              patch.object(poller, "upsert_story_summary") as upsert):
            metrics = poller._upgrade_extractive_summaries(budget, 100.0)
        self.assertEqual(metrics, {"upgrade_selected": 1, "upgrade_ok": 1, "upgrade_failed": 0})
        upsert.assert_called_once()
        self.assertEqual(upsert.call_args.args[1], 42)
        self.assertIn("ORDER BY s.published_at ASC, s.id ASC", connection.execute.call_args.args[0])

    def test_provider_failure_retains_extractive_summary(self):
        budget = unittest.mock.Mock()
        budget.can_attempt.return_value = True
        budget.summarize.return_value = ("extractive fallback", {"provider": "extractive"})
        connection = unittest.mock.Mock()
        connection.execute.return_value.fetchall.return_value = [self._row()]
        with (patch.object(poller, "db_connection", return_value=self.ConnectionContext(connection)),
              patch.object(poller, "upsert_story_summary") as upsert):
            metrics = poller._upgrade_extractive_summaries(budget, 100.0)
        self.assertEqual(metrics, {"upgrade_selected": 1, "upgrade_ok": 0, "upgrade_failed": 1})
        upsert.assert_not_called()

    def test_new_story_summarization_precedes_upgrade(self):
        events = []
        source = {"id": 1, "name": "Fixture", "rss_url": "https://example.test/feed"}
        connection = unittest.mock.Mock()
        context = self.ConnectionContext(connection)
        with (
            patch.object(poller, "db_connection", return_value=context),
            patch.object(poller, "_select_due_sources", return_value=[source]),
            patch.object(poller, "load_reference_data", return_value={
                "categories": {}, "industries": {}, "impact_dimensions": {}
            }),
            patch.object(poller, "fetch_rss_feed", return_value=object()),
            patch.object(poller, "ingest_feed", side_effect=lambda *a, **k: events.append("new-stories") or {
                "articles_found": 1, "articles_processed": 1
            }),
            patch.object(poller, "_upgrade_extractive_summaries", side_effect=lambda *a, **k: events.append("upgrades") or {
                "upgrade_selected": 1, "upgrade_ok": 1, "upgrade_failed": 0
            }),
        ):
            result = poller.poll_once(run_maintenance=False, soft_budget_seconds=20)
        self.assertEqual(events, ["new-stories", "upgrades"])
        self.assertEqual(result["upgrade_ok"], 1)

if __name__ == "__main__":
    unittest.main()
