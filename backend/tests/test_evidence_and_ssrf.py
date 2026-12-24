"""Regression coverage for evidence gating and public-only article fetches."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from analyse import DOT_TITLES, _mock_prompt_response
from connect_dots import _mock_connect_dots
from llm_summarization import _PublicRedirectHandler, _is_public_http_url, fetch_article_text
from urllib.error import URLError
from urllib.request import Request


class ConnectDotsEvidenceTests(unittest.TestCase):
    def story(self, sid, text):
        return {"id": sid, "headline": f"Story {sid}", "article_text": text, "impact_tags": []}

    def test_no_cross_story_evidence_means_no_possibilities_or_chances(self):
        result = _mock_connect_dots([
            self.story(1, "A regional bakery opened a new location in a coastal town."),
            self.story(2, "A software company released an unrelated accounting product."),
        ])
        self.assertEqual(result["evidence"], [])
        self.assertEqual(result["possibilities"], [])
        self.assertEqual(result["chances"], [])

    def test_evidence_based_scenarios_have_no_hardcoded_percentages(self):
        result = _mock_connect_dots([
            self.story(1, "The company expanded battery production after demand increased."),
            self.story(2, "Battery demand increased as the company expanded production capacity."),
        ])
        self.assertTrue(result["evidence"])
        self.assertTrue(result["possibilities"])
        self.assertTrue(result["chances"])
        rendered = json.dumps(result["chances"])
        self.assertNotIn("%", rendered)
        self.assertNotIn("40-50", rendered)
        self.assertNotIn("20-30", rendered)


class NineDotEvidenceTests(unittest.TestCase):
    def test_zero_keyword_score_returns_no_signal(self):
        context = {
            "article_text": "A quiet afternoon passed with ordinary activity across the town.",
            "source_url": "https://example.com/story",
        }
        result = json.loads(_mock_prompt_response(context))
        self.assertEqual(len(result["dots"]), len(DOT_TITLES))
        self.assertTrue(all(dot["insight"].startswith("No signal") for dot in result["dots"]))


class ArticleFetchSsrfTests(unittest.TestCase):
    def test_rejects_non_http_schemes_and_local_or_private_addresses(self):
        for url in (
            "file:///etc/passwd",
            "ftp://example.com/file",
            "http://localhost/article",
            "http://127.0.0.1/article",
            "http://10.0.0.8/article",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::1]/article",
            "http://user:pass@example.com/article",
        ):
            with self.subTest(url=url):
                self.assertFalse(_is_public_http_url(url))

    def test_rejects_dns_names_resolving_to_private_addresses(self):
        with patch("llm_summarization.socket.getaddrinfo", return_value=[
            (None, None, None, None, ("192.168.1.20", 443))
        ]):
            self.assertFalse(_is_public_http_url("https://attacker.example/article"))

    def test_accepts_public_dns_names(self):
        with patch("llm_summarization.socket.getaddrinfo", return_value=[
            (None, None, None, None, ("93.184.216.34", 443))
        ]):
            self.assertTrue(_is_public_http_url("https://publisher.example/article"))


    def test_redirect_to_private_destination_is_blocked(self):
        handler = _PublicRedirectHandler()
        request = Request("https://publisher.example/article")
        with self.assertRaises(URLError):
            handler.redirect_request(
                request, None, 302, "Found", {}, "http://127.0.0.1/admin"
            )

    def test_private_destination_is_rejected_before_opener_runs(self):
        opener = unittest.mock.Mock()
        self.assertEqual(fetch_article_text("http://127.0.0.1/private", opener), "")
        opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
