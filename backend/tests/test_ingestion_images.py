"""Batch 2 image hunting: og:image -> twitter:image -> JSON-LD -> lead <img>."""

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ingestion import _PageImageParser, fetch_page_image, resolve_story_image  # noqa: E402


def parse(html):
    parser = _PageImageParser()
    parser.feed(html)
    return parser


class PageImageParserTests(unittest.TestCase):
    def test_og_image_captured_first(self):
        parser = parse(
            '<meta property="og:image" content="https://cdn.example/og.jpg">'
            '<meta name="twitter:image" content="https://cdn.example/tw.jpg">'
        )
        self.assertEqual(parser.og_image, "https://cdn.example/og.jpg")
        self.assertEqual(parser.image_url, "https://cdn.example/og.jpg")

    def test_twitter_image_when_no_og(self):
        parser = parse('<meta name="twitter:image" content="https://cdn.example/tw.jpg">')
        self.assertEqual(parser.og_image, "")
        self.assertEqual(parser.twitter_image, "https://cdn.example/tw.jpg")

    def test_jsonld_string_image(self):
        parser = parse(
            '<script type="application/ld+json">'
            '{"@type":"NewsArticle","image":"https://cdn.example/ld.jpg"}'
            "</script>"
        )
        self.assertEqual(parser.jsonld_image, "https://cdn.example/ld.jpg")

    def test_jsonld_dict_and_list_image_forms(self):
        parser = parse(
            '<script type="application/ld+json">'
            '{"@type":"Article","image":{"@type":"ImageObject","url":"https://cdn.example/a.jpg"}}'
            "</script>"
        )
        self.assertEqual(parser.jsonld_image, "https://cdn.example/a.jpg")
        parser = parse(
            '<script type="application/ld+json">'
            '{"@graph":[{"@type":"WebPage"},{"image":["https://cdn.example/b.jpg"]}]}'
            "</script>"
        )
        self.assertEqual(parser.jsonld_image, "https://cdn.example/b.jpg")

    def test_jsonld_malformed_ignored(self):
        parser = parse('<script type="application/ld+json">{not json</script>')
        self.assertEqual(parser.jsonld_image, "")

    def test_lead_image_inside_article_skips_logo_and_tiny(self):
        parser = parse(
            "<article>"
            '<img src="/assets/logo.png" width="600" height="200">'
            '<img src="/images/story-hero.jpg" width="1200" height="800">'
            '<img src="/images/second.jpg">'
            "</article>"
        )
        self.assertEqual(parser.lead_image, "/images/story-hero.jpg")

    def test_lead_image_skips_tiny_dimensioned_images(self):
        parser = parse(
            "<main>"
            '<img src="/images/thumb.jpg" width="120" height="90">'
            '<img src="/images/big.jpg">'
            "</main>"
        )
        self.assertEqual(parser.lead_image, "/images/big.jpg")

    def test_no_lead_image_outside_article_or_main(self):
        parser = parse('<div><img src="/images/nav.jpg"></div>')
        self.assertEqual(parser.lead_image, "")


class FetchPageImageTests(unittest.TestCase):
    def _mock_response(self, html):
        response = Mock()
        response.text = html
        response.url = "https://publisher.example/story"
        response.raise_for_status = Mock()
        return response

    def test_priority_twitter_over_jsonld_and_lead(self):
        html = (
            '<meta name="twitter:image" content="/tw.jpg">'
            '<script type="application/ld+json">{"image":"/ld.jpg"}</script>'
            '<article><img src="/lead.jpg"></article>'
        )
        with patch("ingestion.requests.get", return_value=self._mock_response(html)):
            url, source = fetch_page_image("https://publisher.example/story")
        self.assertEqual((url, source), ("https://publisher.example/tw.jpg", "twitter:image"))

    def test_priority_lead_image_last(self):
        html = '<article><p>x</p><img src="https://cdn.example/lead.jpg"></article>'
        with patch("ingestion.requests.get", return_value=self._mock_response(html)):
            url, source = fetch_page_image("https://publisher.example/story")
        self.assertEqual((url, source), ("https://cdn.example/lead.jpg", "lead-image"))


class ResolveStoryImageTests(unittest.TestCase):
    def test_rss_image_wins_without_fetch(self):
        entry = {"media_content": [{"url": "http://cdn.example/rss.jpg", "medium": "image"}]}
        with patch("ingestion.fetch_page_image") as fetch:
            url, source, _fetched = resolve_story_image(entry, "https://publisher.example/story")
        fetch.assert_not_called()
        self.assertEqual(url, "https://cdn.example/rss.jpg")
        self.assertEqual(source, "rss")

    def test_page_fallback_label_and_https_upgrade(self):
        with patch(
            "ingestion.fetch_page_image",
            return_value=("http://cdn.example/tw.jpg", "twitter:image"),
        ):
            url, source, _fetched = resolve_story_image({}, "https://publisher.example/story")
        self.assertEqual(url, "https://cdn.example/tw.jpg")
        self.assertEqual(source, "twitter:image")

    def test_no_fetch_returns_none_source(self):
        url, source, fetched = resolve_story_image(
            {}, "https://publisher.example/story", fetch_fallback=False
        )
        self.assertEqual((url, source, fetched), ("", "none", ""))


if __name__ == "__main__":
    unittest.main()
