import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ingestion import cap_image_width, resolve_story_image
from database import _source_name_from_url


class FastFeedIngestionTests(unittest.TestCase):
    def test_rss_ingestion_does_not_fetch_article_page_for_missing_image(self):
        with patch("ingestion.fetch_og_image") as fetch_image:
            result = resolve_story_image({}, "https://publisher.example/story", fetch_fallback=False)
        self.assertEqual(result[0], "")
        self.assertEqual(result[1], "none")
        fetch_image.assert_not_called()

    def test_cap_image_width_caps_w_and_width_params_at_800(self):
        self.assertEqual(
            cap_image_width("https://cdn.example.com/a.jpg?w=2400&h=900&q=80"),
            "https://cdn.example.com/a.jpg?w=800&h=900&q=80",
        )
        self.assertEqual(
            cap_image_width("https://cdn.example.com/a.jpg?width=1600&x=1"),
            "https://cdn.example.com/a.jpg?width=800&x=1",
        )
        self.assertEqual(
            cap_image_width("https://cdn.example.com/a.jpg?w=600"),
            "https://cdn.example.com/a.jpg?w=600",
        )
        self.assertEqual(cap_image_width("https://cdn.example.com/a.jpg"), "https://cdn.example.com/a.jpg")

    def test_new_topic_feed_names_are_specific(self):
        self.assertEqual(_source_name_from_url("https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml"), "BBC Entertainment")
        self.assertEqual(_source_name_from_url("https://feeds.bbci.co.uk/news/health/rss.xml"), "BBC Health")
        self.assertEqual(_source_name_from_url("https://variety.com/feed/"), "Variety")
        self.assertEqual(_source_name_from_url("https://deadline.com/feed/"), "Deadline")


if __name__ == "__main__":
    unittest.main()
