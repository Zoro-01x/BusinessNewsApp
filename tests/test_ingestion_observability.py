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
                        env={provider["env"]: secret},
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
        self.assertIn("provider=gemini configured=False", log_text)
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


if __name__ == "__main__":
    unittest.main()
