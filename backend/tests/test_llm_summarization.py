import json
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
    clean_summary_text,
    validate_llm_summary,
    validate_summary_context,
    _clean_api_key,
    _safe_provider_error,
    _extract_cloudflare_output,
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

    def test_business_standard_metadata_fixture_is_cleaned_and_rejected_when_short(self):
        fixture = (
            "(Image: Magnific) Sweta Kumari New Delhi 7 min read "
            "Last Updated : Dec 24 2026 | 4:08 PM IST Listen to This Article "
            "WhatsApp has started deploying post-quantum cryptography..."
        )
        cleaned = clean_summary_text(fixture)
        for marker in ("Image:", "min read", "Last Updated", "Listen to This Article"):
            self.assertNotIn(marker.casefold(), cleaned.casefold())
        self.assertEqual(validate_llm_summary(fixture), "")

    def test_metadata_is_removed_before_valid_llm_summary_validation(self):
        fixture = (
            "(Image: Magnific) Sweta Kumari New Delhi 7 min read "
            "Last Updated : Dec 24 2026 | 4:08 PM IST Listen to This Article "
            + VALID_60
        )
        self.assertEqual(validate_llm_summary(fixture), VALID_60)

    def test_quote_led_summaries_are_rejected(self):
        from llm_summarization import validate_llm_summary
        quoted = '"Senior management are responsible for the company\'s latest decision. ' + " ".join(["detail"] * 52) + '."'
        fragment = "Senior management are responsible for the company\'s latest decision. " + " ".join(["detail"] * 52) + "."
        self.assertEqual(validate_llm_summary(quoted), "")
        self.assertEqual(validate_llm_summary(fragment), "")

    def test_cloudflare_provider_uses_native_glm_47_flash_fixture_and_account_endpoint(self):
        from llm_summarization import _provider_call
        fixture_path = Path(__file__).parent / "fixtures" / "cloudflare_glm_4_7_flash_native_response.json"
        documented_native_fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        response = Mock()
        response.json.return_value = documented_native_fixture
        response.raise_for_status.return_value = None
        provider = {
            "name": "cloudflare",
            "kind": "cloudflare",
            "model": "@cf/zai-org/glm-4.7-flash",
            "url": "https://api.cloudflare.com/client/v4/accounts/test-account/ai/run/@cf/zai-org/glm-4.7-flash",
        }
        with patch("llm_summarization.requests.post", return_value=response) as post:
            result = _provider_call(provider, "fixture-token", "Title", VALID_60, "", 5)
        self.assertEqual(result, documented_native_fixture["result"]["response"])
        kwargs = post.call_args.kwargs
        self.assertEqual(post.call_args.args[0], provider["url"])
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer fixture-token")
        self.assertEqual(kwargs["json"]["messages"][0]["role"], "system")
        self.assertEqual(kwargs["timeout"], 5)

    def test_cloudflare_reasoning_only_response_is_rejected_and_logged_without_content(self):
        from llm_summarization import CloudflareEmptyContentWithReasoningError, _cloudflare_call
        fixture_path = Path(__file__).parent / "fixtures" / "cloudflare_glm_4_7_flash_chat_responses.json"
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))["empty_content_with_reasoning"]
        response = Mock()
        response.json.return_value = fixture
        response.raise_for_status.return_value = None
        provider = {
            "name": "cloudflare", "model": "@cf/zai-org/glm-4.7-flash",
            "url": "https://api.cloudflare.com/client/v4/accounts/test-account/ai/run/@cf/zai-org/glm-4.7-flash",
        }
        with (
            patch("llm_summarization.requests.post", return_value=response) as post,
            self.assertLogs("businessnewsapp.llm", level="INFO") as captured,
        ):
            with self.assertRaises(CloudflareEmptyContentWithReasoningError):
                _cloudflare_call(provider, "fixture-token", "Title", VALID_60, "", 5)
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["max_tokens"], 800)
        self.assertIsNone(payload["reasoning_effort"])
        self.assertEqual(payload["chat_template_kwargs"], {"enable_thinking": False})
        log_text = "\\n".join(captured.output)
        self.assertIn("choices_length=1", log_text)
        self.assertIn("finish_reason=length", log_text)
        self.assertIn("content_type=str content_length=0", log_text)
        self.assertIn("reasoning_content_length=", log_text)
        self.assertIn("usage_prompt_tokens=17", log_text)
        self.assertNotIn("PRIVATE_REASONING_TEXT", log_text)
        self.assertNotIn(VALID_60, log_text)

    def test_cloudflare_reasoning_only_failure_has_distinct_metric(self):
        from llm_summarization import _provider_call
        fixture_path = Path(__file__).parent / "fixtures" / "cloudflare_glm_4_7_flash_chat_responses.json"
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))["empty_content_with_reasoning"]
        response = Mock()
        response.json.return_value = fixture
        response.raise_for_status.return_value = None
        with patch("llm_summarization.requests.post", return_value=response):
            budget = SummaryRunBudget(
                env={"CLOUDFLARE_API_TOKEN": "fixture-token", "CLOUDFLARE_ACCOUNT_ID": "test-account"},
                call_provider=_provider_call,
                article_fetcher=lambda _url: "",
                sleeper=lambda _seconds: None,
            )
            _summary, _metadata = budget.summarize("Title", VALID_60)
        self.assertEqual(budget.metrics()["llm_empty_content_with_reasoning"], 1)
        self.assertEqual(budget.metrics()["llm_provider_ok"], {})

    def test_cloudflare_chat_fixture_accepts_normal_content(self):
        from llm_summarization import _cloudflare_call
        fixture_path = Path(__file__).parent / "fixtures" / "cloudflare_glm_4_7_flash_chat_responses.json"
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))["normal_content"]
        response = Mock()
        response.json.return_value = fixture
        response.raise_for_status.return_value = None
        provider = {
            "name": "cloudflare", "model": "@cf/zai-org/glm-4.7-flash",
            "url": "https://api.cloudflare.com/client/v4/accounts/test-account/ai/run/@cf/zai-org/glm-4.7-flash",
        }
        with (
            patch("llm_summarization.requests.post", return_value=response) as post,
            self.assertLogs("businessnewsapp.llm", level="INFO") as captured,
        ):
            output = _cloudflare_call(provider, "fixture-token", "Title", VALID_60, "", 5)
        self.assertEqual(output, VALID_60)
        self.assertEqual(post.call_args.kwargs["json"]["max_tokens"], 800)
        log_text = "\\n".join(captured.output)
        self.assertIn("content_length=", log_text)
        self.assertNotIn(VALID_60, log_text)

    def test_cloudflare_parser_accepts_openai_compatible_chat_completion_shape(self):
        documented_compatible_fixture = {
            "id": "chatcmpl-fixture",
            "object": "chat.completion",
            "model": "@cf/zai-org/glm-4.7-flash",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": VALID_60},
                         "finish_reason": "stop"}],
        }
        self.assertEqual(_extract_cloudflare_output(documented_compatible_fixture), VALID_60)

    def test_cloudflare_parser_accepts_every_supported_response_envelope(self):
        fixtures = (
            ("native result.response", {"success": True, "result": {"response": VALID_60}}),
            ("nested chat choices", {"success": True, "result": {"choices": [
                {"message": {"role": "assistant", "content": VALID_60}}
            ]}}),
            ("nested text choice", {"success": True, "result": {"choices": [
                {"text": VALID_60}
            ]}}),
            ("top-level chat choices", {"choices": [
                {"message": {"role": "assistant", "content": VALID_60}}
            ]}),
            ("top-level text choice", {"choices": [{"text": VALID_60}]}),
            ("string result", {"success": True, "result": VALID_60}),
        )
        for label, payload in fixtures:
            with self.subTest(shape=label):
                self.assertEqual(_extract_cloudflare_output(payload), VALID_60)

    def test_cloudflare_parser_rejects_unknown_or_empty_shapes(self):
        for payload in (
            None,
            [],
            {},
            {"result": {}},
            {"result": {"choices": []}},
            {"choices": [{"message": {"content": ""}}]},
        ):
            with self.subTest(payload_type=type(payload).__name__):
                self.assertIsNone(_extract_cloudflare_output(payload))

    def test_cloudflare_parse_failure_logs_only_top_level_keys(self):
        from llm_summarization import _cloudflare_call
        response = Mock()
        response.json.return_value = {
            "success": True,
            "errors": [{"code": "BAD_GATEWAY", "message": "upstream failed PRIVATE_SECRET_VALUE"}],
            "result": {"unexpected": "PRIVATE_RESPONSE_CONTENT"},
            "api_key": "PRIVATE_SECRET_VALUE",
        }
        response.raise_for_status.return_value = None
        provider = {
            "name": "cloudflare", "model": "@cf/zai-org/glm-4.7-flash",
            "url": "https://api.cloudflare.com/client/v4/accounts/test-account/ai/run/@cf/zai-org/glm-4.7-flash",
        }
        with (
            patch("llm_summarization.requests.post", return_value=response),
            self.assertLogs("businessnewsapp.llm", level="WARNING") as captured,
        ):
            with self.assertRaisesRegex(ValueError, "Unrecognized Cloudflare"):
                _cloudflare_call(provider, "PRIVATE_SECRET_VALUE", "Title", VALID_60, "", 5)
        log_text = "\n".join(captured.output)
        self.assertIn("result_type=dict", log_text)
        self.assertIn("result_keys=unexpected", log_text)
        self.assertIn("success=True", log_text)
        self.assertIn("errors=BAD_GATEWAY:upstream failed [redacted]", log_text)
        self.assertNotIn("PRIVATE_RESPONSE_CONTENT", log_text)
        self.assertNotIn("PRIVATE_SECRET_VALUE", log_text)

    def test_cloudflare_requires_both_account_id_and_api_token(self):
        budget, calls = self.budget(
            [VALID_60],
            {"CLOUDFLARE_API_TOKEN": "token"},
        )
        budget.env = {"CLOUDFLARE_API_TOKEN": "token"}
        cloudflare = next(provider for provider in PROVIDERS if provider["name"] == "cloudflare")
        self.assertFalse(budget._provider_configured(cloudflare))
        budget.env["CLOUDFLARE_ACCOUNT_ID"] = "account"
        self.assertTrue(budget._provider_configured(cloudflare))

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
        retry_prompt = calls[1][1]
        self.assertIn("The previous summary was 10 words.", retry_prompt)
        self.assertIn("add exactly 50 words", retry_prompt)
        self.assertIn(SHORT, retry_prompt)
        self.assertIn("exactly four complete sentences", retry_prompt)
        self.assertIn("exactly 60 words", retry_prompt)
        self.assertEqual(budget.metrics()["llm_retry"], 1)

    def test_too_long_is_retried_and_never_published(self):
        budget, calls = self.budget(
            [LONG, LONG, VALID_60],
            {"GROQ_API_KEY": "g", "CLOUDFLARE_API_TOKEN": "m", "CLOUDFLARE_ACCOUNT_ID": "account"},
        )
        summary, meta = budget.summarize("Title", VALID_60)
        self.assertEqual(meta["provider"], "groq")
        self.assertEqual(len(calls), 3)
        self.assertEqual(budget.metrics()["llm_retry"], 1)

    def test_groq_validation_failures_are_not_provider_errors_and_fall_through(self):
        calls = []
        def provider(cfg, *_args):
            calls.append(cfg["name"])
            if cfg["name"] == "cloudflare":
                return SHORT
            return VALID_60

        budget = SummaryRunBudget(
            env={"GROQ_API_KEY": "g", "CLOUDFLARE_API_TOKEN": "m", "CLOUDFLARE_ACCOUNT_ID": "account"},
            call_provider=provider,
            article_fetcher=lambda _url: "",
            sleeper=lambda _seconds: None,
        )
        summary, metadata = budget.summarize("Title", VALID_60)
        self.assertEqual(metadata["provider"], "groq")
        self.assertEqual(calls, ["cloudflare", "cloudflare", "groq"])
        self.assertEqual(budget.metrics()["llm_attempted"], 1)
        self.assertEqual(budget.metrics()["llm_retry"], 1)
        self.assertEqual(budget.metrics()["llm_provider_errors"], {})
        self.assertEqual(budget.metrics()["llm_provider_ok"], {"groq": 1})

    def test_provider_429_falls_through_to_next_provider(self):
        budget, calls = self.budget(
            [RuntimeError("429"), VALID_60],
            {"GROQ_API_KEY": "g", "CLOUDFLARE_API_TOKEN": "m", "CLOUDFLARE_ACCOUNT_ID": "account"},
        )
        summary, meta = budget.summarize("Title", VALID_60)
        self.assertEqual(meta["provider"], "groq")
        self.assertEqual([call[0] for call in calls], ["cloudflare", "groq"])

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
                    if cfg["name"] == "cloudflare":
                        raise ProviderError(status)
                    return VALID_60

                budget = SummaryRunBudget(
                    env={"GROQ_API_KEY": "g", "CLOUDFLARE_API_TOKEN": "m", "CLOUDFLARE_ACCOUNT_ID": "account"},
                    call_provider=provider,
                    article_fetcher=lambda _url: "",
                    sleeper=lambda _seconds: None,
                )
                budget.summarize("Title first", VALID_60)
                budget.summarize("Title second", VALID_60)
                self.assertEqual(calls, ["cloudflare", "groq", "groq"])
                self.assertEqual(budget.metrics()["llm_provider_circuit_open"], {"cloudflare": f"http_{status}"})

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
        budget.summarize("Title one", VALID_60)
        budget.summarize("Title two", VALID_60)
        self.assertEqual(len(call_times), 2)
        self.assertGreaterEqual(call_times[1] - call_times[0], 18.0)

    def test_article_input_is_capped_at_300_words(self):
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
        self.assertEqual(len(seen[0].split()), 300)

    def test_all_providers_down_uses_extractive_fallback(self):
        budget, calls = self.budget(
            [RuntimeError("down"), RuntimeError("down"), RuntimeError("down")],
            {"GROQ_API_KEY": "g", "CLOUDFLARE_API_TOKEN": "m", "CLOUDFLARE_ACCOUNT_ID": "account", "OPENROUTER_API_KEY": "o"},
        )
        summary, meta = budget.summarize("Title", VALID_60)
        self.assertEqual(meta["provider"], "extractive")
        self.assertTrue(summary.endswith((".", "!", "?")))
        self.assertEqual(budget.metrics()["llm_fallback_extractive"], 1)
        self.assertEqual([call[0] for call in calls], ["cloudflare", "groq", "openrouter"])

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
        for index in range(MAX_LLM_SUMMARIES_PER_RUN):
            budget.summarize(f"Title {index}", VALID_60)
        before = len(calls)
        summary, meta = budget.summarize("Title after cap", VALID_60)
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


    def test_trailing_ellipsis_fragment_is_removed_before_llm_validation(self):
        from llm_summarization import clean_summary_text
        raw = VALID_60 + " The pilot concluded his speech...."
        self.assertEqual(clean_summary_text(raw), VALID_60)
        self.assertEqual(validate_llm_summary(raw), VALID_60)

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
        self.assertEqual(calls, ["cloudflare", "groq", "openrouter"])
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


    def test_provider_chain_is_cloudflare_groq_openrouter(self):
        self.assertEqual([p["name"] for p in PROVIDERS], ["cloudflare", "groq", "openrouter"])

    def test_compression_caps_at_300_and_keeps_lead_numbers_and_names(self):
        from llm_summarization import compress_article_input
        article = ("Acme announced a major expansion across three regions this morning. "
                   "The company expects stronger demand from industrial customers next year. "
                   "On Tuesday, Acme CEO Jane Doe said revenue will rise by 18 percent. "
                   + " ".join(f"Additional background detail{i} describes the market outlook." for i in range(80)))
        compressed, before = compress_article_input(article, "Acme expansion")
        self.assertGreater(before, 300)
        self.assertLessEqual(len(compressed.split()), 300)
        self.assertIn("Acme announced a major expansion", compressed)
        self.assertIn("The company expects stronger demand", compressed)
        self.assertIn("18 percent", compressed)
        self.assertIn("Jane Doe", compressed)

    def test_validation_retry_omits_article_and_title(self):
        captured = []
        def provider(cfg, key, title, article, correction, timeout):
            captured.append((title, article, correction))
            return SHORT if len(captured) == 1 else VALID_60
        budget = SummaryRunBudget(env={"GROQ_API_KEY": "g"}, call_provider=provider,
                                  article_fetcher=lambda _url: "", sleeper=lambda _seconds: None)
        summary, meta = budget.summarize("Title", VALID_60)
        self.assertEqual(meta["provider"], "groq")
        self.assertEqual(captured[1][0], "")
        self.assertEqual(captured[1][1], "")
        self.assertIn(SHORT, captured[1][2])
        self.assertIn("The previous summary was 10 words.", captured[1][2])
        self.assertIn("add exactly 50 words", captured[1][2])
        self.assertIn("exactly four complete sentences", captured[1][2])
        self.assertIn("exactly 60 words", captured[1][2])
        self.assertGreater(budget.metrics()["retry_input_words"], 0)


    def test_summary_prompt_requires_exactly_60_words_and_four_sentences(self):
        from llm_summarization import SYSTEM_PROMPT
        self.assertIn("exactly 60 words", SYSTEM_PROMPT)
        self.assertIn("exactly four", SYSTEM_PROMPT)
        self.assertIn("Count the words in the summary before responding", SYSTEM_PROMPT)
        self.assertIn("strict JSON object", SYSTEM_PROMPT)
        self.assertIn("glossary", SYSTEM_PROMPT)
        self.assertIn("why_it_matters", SYSTEM_PROMPT)
        self.assertIn("Output only this JSON object", SYSTEM_PROMPT)

    def test_failed_summary_word_count_metrics_and_logs_are_content_free(self):
        responses = []
        invalid_outputs = [SHORT, " ".join(["excess"] * 70), " ".join(["plain"] * 60)]
        for invalid in invalid_outputs:
            responses.extend([invalid, VALID_60])
        budget = SummaryRunBudget(
            env={"GROQ_API_KEY": "g"},
            call_provider=lambda *_args: responses.pop(0),
            article_fetcher=lambda _url: "",
            sleeper=lambda _seconds: None,
        )
        with self.assertLogs("businessnewsapp.llm", level="WARNING") as captured:
            for index in range(3):
                summary, metadata = budget.summarize(f"Story {index}", VALID_60)
                self.assertEqual(metadata["provider"], "groq")
        log_text = "\\n".join(captured.output)
        self.assertIn("summary_validation_failed provider=groq attempt=1 word_count=10 bucket=under_55", log_text)
        self.assertIn("summary_validation_failed provider=groq attempt=1 word_count=70 bucket=over_65", log_text)
        self.assertIn("summary_validation_failed provider=groq attempt=1 word_count=60 bucket=55_to_65", log_text)
        self.assertNotIn(SHORT, log_text)
        self.assertNotIn("excess excess", log_text)
        self.assertNotIn("plain plain", log_text)
        metrics = budget.metrics()
        self.assertEqual(metrics["summary_validation_failures"], 3)
        self.assertEqual(metrics["summary_word_count_distribution"],
                         {"under_55": 1, "55_to_65": 1, "over_65": 1})
        self.assertEqual(metrics["summary_word_count_min"], 10)
        self.assertEqual(metrics["summary_word_count_max"], 70)
        self.assertEqual(metrics["summary_word_count_avg"], 46.67)

    def test_retry_adjustment_direction_is_exact(self):
        captured = []
        def provider(_cfg, _key, _title, _article, correction, _timeout):
            captured.append(correction)
            return SHORT if len(captured) == 1 else VALID_60
        budget = SummaryRunBudget(env={"GROQ_API_KEY": "g"}, call_provider=provider,
                                  article_fetcher=lambda _url: "", sleeper=lambda _seconds: None)
        budget.summarize("Title", VALID_60)
        self.assertIn("add exactly 50 words", captured[1])
        captured.clear()
        def long_provider(_cfg, _key, _title, _article, correction, _timeout):
            captured.append(correction)
            return " ".join(["long"] * 70) if len(captured) == 1 else VALID_60
        budget = SummaryRunBudget(env={"GROQ_API_KEY": "g"}, call_provider=long_provider,
                                  article_fetcher=lambda _url: "", sleeper=lambda _seconds: None)
        budget.summarize("Title", VALID_60)
        self.assertIn("remove exactly 10 words", captured[1])

    def test_near_duplicate_cluster_reuses_summary_without_second_call(self):
        calls = []
        budget = SummaryRunBudget(env={"GROQ_API_KEY": "g"},
                                  call_provider=lambda cfg, *_args: (calls.append(cfg["name"]) or VALID_60),
                                  article_fetcher=lambda _url: "", sleeper=lambda _seconds: None)
        first, meta = budget.summarize("Acme announces major factory expansion in Texas", VALID_60)
        second, reused_meta = budget.summarize("Acme announces major factory expansion in Texas today", VALID_60)
        self.assertEqual(first, second)
        self.assertEqual(meta, reused_meta)
        self.assertEqual(calls, ["groq"])
        self.assertEqual(budget.metrics()["cluster_reuse"], 1)
        self.assertEqual(budget.metrics()["llm_attempted"], 1)

    def test_uncategorized_story_skips_llm_and_uses_extractive(self):
        calls = []
        budget = SummaryRunBudget(env={"GROQ_API_KEY": "g"},
                                  call_provider=lambda *args: (calls.append(args) or VALID_60),
                                  article_fetcher=lambda _url: "", sleeper=lambda _seconds: None)
        summary, meta = budget.summarize("Local entertainment item", VALID_60,
                                         classification={"category_slug": "uncategorized"})
        self.assertEqual(meta["provider"], "extractive")
        self.assertEqual(calls, [])
        self.assertEqual(budget.metrics()["llm_attempted"], 0)
        self.assertEqual(budget.metrics()["llm_skipped_irrelevant"], 1)

    def test_cloudflare_timeout_is_20_seconds(self):
        seen = []
        budget = SummaryRunBudget(
            env={"CLOUDFLARE_API_TOKEN": "token", "CLOUDFLARE_ACCOUNT_ID": "account"},
            call_provider=lambda cfg, key, title, article, correction, timeout: (seen.append(timeout) or VALID_60),
            article_fetcher=lambda _url: "", sleeper=lambda _seconds: None)
        budget.summarize("Title", VALID_60)
        self.assertEqual(seen, [20])

    def test_input_word_metrics_and_provider_success_alias(self):
        budget = SummaryRunBudget(env={"GROQ_API_KEY": "g"}, call_provider=lambda *_args: VALID_60,
                                  article_fetcher=lambda _url: "")
        budget.summarize("Title", VALID_60)
        metrics = budget.metrics()
        self.assertEqual(metrics["llm_input_words_total"], metrics["llm_input_words_avg"])
        self.assertEqual(metrics["provider_successes"], {"groq": 1})



    def test_glossary_terms_not_present_in_summary_are_dropped(self):
        payload = {
            "summary": VALID_60,
            "glossary": [
                {"term": "repo rate", "definition": "Rate at which the central bank lends to banks."}
            ],
            "why_it_matters": "Borrowers may pay less on new loans.",
        }
        summary, glossary, why = validate_summary_context(json.dumps(payload))
        self.assertEqual(summary, VALID_60)
        self.assertEqual(glossary, [])
        self.assertEqual(why, "Borrowers may pay less on new loans.")

    def test_banned_why_it_matters_phrase_is_rejected_to_null(self):
        payload = {
            "summary": VALID_60,
            "glossary": [],
            "why_it_matters": "This is an important development.",
        }
        summary, glossary, why = validate_summary_context(json.dumps(payload))
        self.assertEqual(summary, VALID_60)
        self.assertEqual(glossary, [])
        self.assertIsNone(why)

    def test_malformed_glossary_keeps_valid_summary_and_clears_context(self):
        payload = {
            "summary": VALID_60,
            "glossary": "not-an-array",
            "why_it_matters": "Borrowers may pay less on new loans.",
        }
        summary, glossary, why = validate_summary_context(json.dumps(payload))
        self.assertEqual(summary, VALID_60)
        self.assertEqual(glossary, [])
        self.assertIsNone(why)

    def test_valid_context_is_returned_with_summary_from_one_provider_call(self):
        payload = {
            "summary": VALID_60,
            "glossary": [
                {"term": "customer demand", "definition": "How much people or businesses want to buy."},
                {"term": "production capacity", "definition": "How much a factory can make."},
                {"term": "regional manufacturing expansion", "definition": "A larger production operation in more locations."},
            ],
            "why_it_matters": "More factory jobs may become available.",
        }
        calls = []
        budget = SummaryRunBudget(
            env={"GROQ_API_KEY": "fixture"},
            call_provider=lambda *_args: (calls.append(1) or json.dumps(payload)),
            article_fetcher=lambda _url: "",
            sleeper=lambda _seconds: None,
        )
        summary, metadata = budget.summarize("A different headline", VALID_60)
        self.assertEqual(summary, VALID_60)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(metadata["glossary"]), 3)
        self.assertEqual(metadata["why_it_matters"], "More factory jobs may become available.")

if __name__ == "__main__":
    unittest.main()
