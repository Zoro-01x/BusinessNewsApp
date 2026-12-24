import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from llm_summarization import (
    MAX_LLM_SUMMARIES_PER_RUN,
    PROVIDERS,
    SummaryRunBudget,
    fetch_article_text,
    validate_llm_summary,
    _clean_api_key,
    _safe_provider_error,
)

VALID_60 = (
    "Company leaders announced a regional manufacturing expansion after customer demand strengthened. "
    "The plan adds production capacity and is expected to support new orders from industrial buyers. "
    "Management said suppliers and local contractors will take part in the project. "
    "Workers in the affected facilities may see additional hiring as construction progresses. "
    "The company will publish detailed milestones after its board approves the final budget."
)
SHORT = "The company reported higher quarterly revenue after customer demand improved."
LONG = " ".join(["reported"] * 66) + "."


class LlmSummaryTests(unittest.TestCase):
    def budget(self, responses=None, env=None, fetcher=None):
        queue = list(responses or [])
        calls = []
        def provider(provider_cfg, key, title, article, correction, timeout):
            calls.append((provider_cfg["name"], correction, timeout))
            item = queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        budget = SummaryRunBudget(
            env=env if env is not None else {"GROQ_API_KEY": "fixture"},
            call_provider=provider,
            article_fetcher=fetcher or (lambda _url: ""),
            sleeper=lambda _seconds: None,
        )
        return budget, calls

    def test_cloudflare_provider_uses_account_endpoint_and_extracts_response(self):
        from llm_summarization import _provider_call
        response = Mock()
        response.json.return_value = {"success": True, "result": {"response": VALID_60}}
        response.raise_for_status.return_value = None
        provider = {
            "name": "cloudflare",
            "kind": "cloudflare",
            "model": "@cf/zai-org/glm-4.7-flash",
            "url": "https://api.cloudflare.com/client/v4/accounts/test-account/ai/run/@cf/zai-org/glm-4.7-flash",
        }
        with patch("llm_summarization.requests.post", return_value=response) as post:
            result = _provider_call(provider, "fixture-token", "Title", VALID_60, "", 5)
        self.assertEqual(result, VALID_60)
        kwargs = post.call_args.kwargs
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer fixture-token")
        self.assertEqual(kwargs["json"]["max_tokens"], 180)
        self.assertEqual(kwargs["timeout"], 5)

    def test_cloudflare_requires_both_account_id_and_api_token(self):
        budget, calls = self.budget(
            [VALID_60],
            {"CLOUDFLARE_API_TOKEN": "token"},
        )
        budget.env = {"CLOUDFLARE_API_TOKEN": "token"}
        self.assertFalse(budget._provider_configured(PROVIDERS[1]))
        budget.env["CLOUDFLARE_ACCOUNT_ID"] = "account"
        self.assertTrue(budget._provider_configured(PROVIDERS[1]))

    def test_cloudflare_summary_uses_configured_account_id(self):
        captured = []
        budget = SummaryRunBudget(
            env={"CLOUDFLARE_API_TOKEN": "token", "CLOUDFLARE_ACCOUNT_ID": "cf-account"},
            call_provider=lambda cfg, *_args: (captured.append(cfg) or VALID_60),
            article_fetcher=lambda _url: "",
            sleeper=lambda _seconds: None,
        )
        summary, meta = budget.summarize("Title", VALID_60)
        self.assertEqual(meta["provider"], "cloudflare")
        self.assertEqual(
            captured[0]["url"],
            "https://api.cloudflare.com/client/v4/accounts/cf-account/ai/run/@cf/zai-org/glm-4.7-flash",
        )

    def test_valid_primary_summary_is_accepted(self):
        budget, calls = self.budget([VALID_60])
        summary, meta = budget.summarize("A different title", VALID_60)
        self.assertEqual(summary, VALID_60)
        self.assertEqual(meta["provider"], "groq")
        self.assertEqual(len(calls), 1)
        self.assertTrue(55 <= len(summary.split()) <= 65)

    def test_too_short_retries_same_provider_with_correction(self):
        budget, calls = self.budget([SHORT, VALID_60])
        summary, meta = budget.summarize("Title", VALID_60)
        self.assertEqual(meta["provider"], "groq")
        self.assertEqual(len(calls), 2)
        self.assertIn("Correction:", calls[1][1])
        self.assertEqual(budget.metrics()["llm_retry"], 1)

    def test_too_long_is_retried_and_never_published(self):
        budget, calls = self.budget(
            [LONG, LONG, VALID_60],
            {"GROQ_API_KEY": "g", "CLOUDFLARE_API_TOKEN": "m", "CLOUDFLARE_ACCOUNT_ID": "account"},
        )
        summary, meta = budget.summarize("Title", VALID_60)
        self.assertEqual(meta["provider"], "cloudflare")
        self.assertEqual(len(calls), 3)
        self.assertEqual(budget.metrics()["llm_retry"], 1)

    def test_provider_429_falls_through_to_next_provider(self):
        budget, calls = self.budget(
            [RuntimeError("429"), VALID_60],
            {"GROQ_API_KEY": "g", "CLOUDFLARE_API_TOKEN": "m", "CLOUDFLARE_ACCOUNT_ID": "account"},
        )
        summary, meta = budget.summarize("Title", VALID_60)
        self.assertEqual(meta["provider"], "cloudflare")
        self.assertEqual([call[0] for call in calls], ["groq", "cloudflare"])

    def test_auth_and_rate_limit_statuses_open_provider_circuit_for_run(self):
        from types import SimpleNamespace

        class ProviderError(RuntimeError):
            def __init__(self, status):
                super().__init__(f"HTTP {status}")
                self.response = SimpleNamespace(
                    status_code=status,
                    headers={},
                    json=lambda: {"error": {"code": status, "message": "quota/auth failure"}},
                )

        for status in (401, 403, 429):
            with self.subTest(status=status):
                calls = []
                def provider(cfg, *_args):
                    calls.append(cfg["name"])
                    if cfg["name"] == "groq":
                        raise ProviderError(status)
                    return VALID_60

                budget = SummaryRunBudget(
                    env={"GROQ_API_KEY": "g", "CLOUDFLARE_API_TOKEN": "m", "CLOUDFLARE_ACCOUNT_ID": "account"},
                    call_provider=provider,
                    article_fetcher=lambda _url: "",
                    sleeper=lambda _seconds: None,
                )
                budget.summarize("Title", VALID_60)
                budget.summarize("Title", VALID_60)
                self.assertEqual(calls, ["groq", "cloudflare", "cloudflare"])
                self.assertEqual(budget.metrics()["llm_provider_circuit_open"], {"groq": f"http_{status}"})

    def test_groq_calls_are_spaced_to_respect_token_and_request_limits(self):
        now = [100.0]
        call_times = []
        def provider(*_args):
            call_times.append(now[0])
            return VALID_60
        budget = SummaryRunBudget(
            env={"GROQ_API_KEY": "g"},
            clock=lambda: now[0],
            call_provider=provider,
            article_fetcher=lambda _url: "",
            sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
        )
        budget.summarize("Title", VALID_60)
        budget.summarize("Title", VALID_60)
        self.assertEqual(len(call_times), 2)
        self.assertGreaterEqual(call_times[1] - call_times[0], 18.0)

    def test_article_input_is_capped_at_1200_words(self):
        seen = []
        article = " ".join(f"fact{i}" for i in range(1300))
        budget = SummaryRunBudget(
            env={"GROQ_API_KEY": "g"},
            call_provider=lambda _cfg, _key, _title, text, _correction, _timeout: (seen.append(text) or VALID_60),
            article_fetcher=lambda _url: "",
            sleeper=lambda _seconds: None,
        )
        summary, meta = budget.summarize("Title", article)
        self.assertEqual(meta["provider"], "groq")
        self.assertEqual(len(seen[0].split()), 1200)

    def test_all_providers_down_uses_extractive_fallback(self):
        budget, calls = self.budget(
            [RuntimeError("down"), RuntimeError("down"), RuntimeError("down")],
            {"GROQ_API_KEY": "g", "CLOUDFLARE_API_TOKEN": "m", "CLOUDFLARE_ACCOUNT_ID": "account", "OPENROUTER_API_KEY": "o"},
        )
        summary, meta = budget.summarize("Title", VALID_60)
        self.assertEqual(meta["provider"], "extractive")
        self.assertTrue(summary.endswith((".", "!", "?")))
        self.assertEqual(budget.metrics()["llm_fallback_extractive"], 1)
        self.assertEqual([call[0] for call in calls], ["groq", "cloudflare", "openrouter"])

    def test_missing_keys_skip_every_provider(self):
        budget, calls = self.budget([], {})
        summary, meta = budget.summarize("Title", VALID_60)
        self.assertEqual(calls, [])
        self.assertEqual(meta["provider"], "extractive")
        self.assertEqual(budget.metrics()["llm_attempted"], 0)

    def test_article_fetch_failure_is_silent_and_uses_rss_fallback(self):
        fetch = Mock(side_effect=RuntimeError("network unavailable"))
        budget, calls = self.budget(
            [RuntimeError("provider unavailable")],
            {"GROQ_API_KEY": "fixture"},
            fetcher=fetch,
        )
        summary, meta = budget.summarize("Title", SHORT, article_url="https://example.invalid/a")
        fetch.assert_called_once_with("https://example.invalid/a")
        self.assertEqual([call[0] for call in calls], ["groq"])
        self.assertEqual(meta["provider"], "extractive")

    def test_fetch_uses_six_second_timeout_and_extracts_main_text(self):
        class Response:
            headers = {"Content-Type": "text/html; charset=utf-8"}
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, _limit):
                return b"<html><nav>Ignore menu</nav><main><article><p>Main story facts.</p></article></main></html>"
        seen = {}
        def opener(request, timeout):
            seen["timeout"] = timeout
            seen["url"] = request.full_url
            return Response()
        with patch("llm_summarization.socket.getaddrinfo", return_value=[(None, None, None, None, ("93.184.216.34", 443))]):
            text = fetch_article_text("https://example.invalid/story", opener)
        self.assertEqual(seen["timeout"], 6)
        self.assertEqual(text, "Main story facts.")

    def test_word_validation_rejects_bad_punctuation_and_title_repetition(self):
        self.assertEqual(validate_llm_summary(VALID_60[:-1]), "")
        self.assertEqual(validate_llm_summary("A " * 60 + ".", "A " * 60), "")

    def test_fifteen_summary_run_cap_then_extractive(self):
        budget, calls = self.budget([VALID_60] * 15)
        for _ in range(MAX_LLM_SUMMARIES_PER_RUN):
            budget.summarize("Title", VALID_60)
        before = len(calls)
        summary, meta = budget.summarize("Title", VALID_60)
        self.assertEqual(len(calls), before)
        self.assertEqual(meta["provider"], "extractive")

    def test_three_article_mock_fixture_word_counts(self):
        fixtures = [
            ("Central bank changes policy", VALID_60),
            ("Manufacturer expands capacity", VALID_60),
            ("Retailer reports stronger demand", VALID_60),
        ]
        counts = []
        for title, _article in fixtures:
            budget, _calls = self.budget([VALID_60])
            summary, meta = budget.summarize(title, VALID_60)
            self.assertEqual(meta["provider"], "groq")
            counts.append(len(summary.split()))
        self.assertEqual(counts, [63, 63, 63])
        print("LLM_FIXTURE_WORD_COUNTS=" + ",".join(map(str, counts)))


    def test_provider_key_is_normalized_before_header_use(self):
        seen = []
        budget = SummaryRunBudget(
            env={"GROQ_API_KEY": '  "fixture-secret"  \r\n'},
            call_provider=lambda provider, key, *_args: (seen.append(key) or VALID_60),
            article_fetcher=lambda _url: "",
        )
        summary, meta = budget.summarize("Title", VALID_60)
        self.assertEqual(meta["provider"], "groq")
        self.assertEqual(_clean_api_key('  "fixture-secret"  \r\n'), "fixture-secret")
        self.assertEqual(seen, ["fixture-secret"])

    def test_instant_provider_failures_do_not_consume_wall_clock_budget(self):
        now = [100.0]
        calls = []
        def provider(cfg, key, title, article, correction, timeout):
            calls.append(cfg["name"])
            raise RuntimeError("instant failure")
        budget = SummaryRunBudget(
            env={"GROQ_API_KEY": "g", "CLOUDFLARE_API_TOKEN": "m", "CLOUDFLARE_ACCOUNT_ID": "account", "OPENROUTER_API_KEY": "o"},
            clock=lambda: now[0],
            call_provider=provider,
            article_fetcher=lambda _url: "",
        )
        budget.summarize("Title", VALID_60)
        self.assertEqual(calls, ["groq", "cloudflare", "openrouter"])
        self.assertEqual(budget._remaining(), 90.0)

    def test_provider_error_reason_is_logged_safely_and_truncated(self):
        from types import SimpleNamespace
        response = SimpleNamespace(
            status_code=403,
            json=lambda: {"error": {
                "status": "PERMISSION_DENIED",
                "message": "API_KEY_INVALID " + ("x" * 150),
            }},
        )
        exc = RuntimeError("provider failure")
        exc.response = response
        status, code, error_type, reason = _safe_provider_error(
            exc, "fixture-secret", ("private prompt",)
        )
        self.assertEqual(status, 403)
        self.assertEqual(code, "PERMISSION_DENIED")
        self.assertLessEqual(len(reason), 120)
        self.assertNotIn("fixture-secret", reason)
        self.assertNotIn("private prompt", reason)


if __name__ == "__main__":
    unittest.main()
