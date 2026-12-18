import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ingestion import resolve_story_image
from database import _source_name_from_url


class FastFeedIngestionTests(unittest.TestCase):
    def test_rss_ingestion_does_not_fetch_article_page_for_missing_image(self):
        with patch("ingestion.fetch_og_image") as fetch_image:
            result = resolve_story_image({}, "https://publisher.example/story", fetch_fallback=False)
        self.assertEqual(result[0], "")
        self.assertEqual(result[1], "none")
        fetch_image.assert_not_called()

    def test_new_topic_feed_names_are_specific(self):
        self.assertEqual(_source_name_from_url("https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml"), "BBC Entertainment")
        self.assertEqual(_source_name_from_url("https://feeds.bbci.co.uk/news/health/rss.xml"), "BBC Health")
        self.assertEqual(_source_name_from_url("https://variety.com/feed/"), "Variety")
        self.assertEqual(_source_name_from_url("https://deadline.com/feed/"), "Deadline")


if __name__ == "__main__":
    unittest.main()
