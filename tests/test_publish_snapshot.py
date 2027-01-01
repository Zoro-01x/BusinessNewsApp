import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import publish_snapshot as ps

RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>Example</title>
<item><title>Company revenue rises sharply</title>
<link>https://example.com/a?utm_source=rss</link>
<description>&lt;p&gt;Revenue rose as demand improved across regions and hiring stayed steady through the quarter for the company and its suppliers in India.&lt;/p&gt;</description>
<pubDate>Thu, 31 Dec 2026 23:00:00 GMT</pubDate></item>
<item><title>Company revenue rises sharply</title>
<link>https://example.com/b</link>
<description>Duplicate headline from another feed entry.</description>
<pubDate>Thu, 31 Dec 2026 22:00:00 GMT</pubDate></item>
<item><title>Old story</title><link>https://example.com/old</link>
<description>Too old to include in the snapshot window at all.</description>
<pubDate>Mon, 01 Dec 2026 10:00:00 GMT</pubDate></item>
</channel></rss>"""


class PublishSnapshotTest(unittest.TestCase):
    def test_parse_feed_shape_ids_and_age_window(self):
        now = datetime(2027, 1, 1, tzinfo=timezone.utc)
        stories = ps.parse_feed(RSS, "Example", "business-economy", now)
        self.assertEqual(len(stories), 2)  # old story dropped
        first = stories[0]
        self.assertEqual(first["source_url"], "https://example.com/a")  # utm stripped
        self.assertGreaterEqual(first["id"], ps.ID_BASE)
        self.assertEqual(first["category_name"], "Business & Economy")
        self.assertNotIn("<p>", first["summary_60"])
        self.assertLessEqual(len(first["summary_60"].split()), 61)

    def test_dedupe_by_title_and_stable_id(self):
        now = datetime(2027, 1, 1, tzinfo=timezone.utc)
        stories = ps.dedupe(ps.parse_feed(RSS, "Example", "business-economy", now))
        self.assertEqual(len(stories), 1)
        self.assertEqual(ps.story_id("https://example.com/a"), ps.story_id("https://example.com/a"))

    def test_excerpt_fallback_is_honest(self):
        self.assertIn("original article", ps.excerpt("", "Headline", "Example"))


if __name__ == "__main__":
    unittest.main()
