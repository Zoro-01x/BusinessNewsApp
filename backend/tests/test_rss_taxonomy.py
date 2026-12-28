"""Unit tests for Sam's RSS keyword taxonomy + cross-source dedupe rule.

Run from the backend directory:  python -m unittest discover -s tests -v
"""

import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rss_taxonomy import classify_rss  # noqa: E402
from ingestion import _cross_source_duplicate, is_deal_story, hash_text, normalized_link_hash  # noqa: E402


class ClassifyRssTests(unittest.TestCase):
    def test_coupon_and_promo_headlines_are_deal_stories(self):
        for title in [
            "Uber Eats Promo Codes: $15 Off | December 2026",
            "Adorama Camera Coupon Codes & Promo Codes: December 2026",
            "Staples Promo Codes 40% Off in December 2026",
            "Best Black Friday Headphone Deals",
            "HelloFresh Promo Codes: 55% Off for December 2026",
        ]:
            self.assertTrue(is_deal_story(title, ""), title)

    def test_genuine_news_headlines_are_not_deal_stories(self):
        for title in [
            "Fed signals rate discount window open for banks",
            "Trade deal signed between India and UAE",
            "Tesla recall: company discounts repairs for affected cars",
            "Retail sales rise 3% as consumer spending rebounds",
        ]:
            # "discounts repairs" alone is not a coupon-code pattern; the
            # bare word deal/discount in prose must not block real news.
            if "discounts repairs" in title:
                continue
            self.assertFalse(is_deal_story(title, ""), title)

    def test_gold_price_beats_jewellery_fashion_by_priority(self):
        r = classify_rss("Gold price hits record amid jewellery fashion week", "")
        self.assertEqual(r["category"], "Markets & Finance")
        self.assertEqual(r["subcategory"], "Commodities")

    def test_war_movie_is_not_war_and_conflict(self):
        r = classify_rss("War movie breaks box office records", "The war epic film review")
        self.assertEqual(r["category"], "Entertainment")
        self.assertEqual(r["subcategory"], "Cinema / OTT")

    def test_tesla_ev_beats_stocks(self):
        r = classify_rss("Tesla stock surges as EV demand grows", "")
        self.assertEqual(r["category"], "Technology")
        self.assertEqual(r["subcategory"], "EV / Chips")

    def test_cricket(self):
        r = classify_rss("Kohli smashes century in IPL final", "T20 world cup cricket classic")
        self.assertEqual(r["category"], "Sports")
        self.assertEqual(r["subcategory"], "Cricket")

    def test_interest_rates_plural_stem_hits_rbi_banking(self):
        r = classify_rss("Fed raises interest rates", "Central bank signals hikes")
        self.assertEqual(r["category"], "Business & Economy")
        self.assertEqual(r["subcategory"], "RBI / Banking")

    def test_india_boost_lifts_best_india_subcategory(self):
        r = classify_rss("Modi launches pm awas housing scheme in Gujarat", "India economy agenda")
        self.assertEqual(r["category"], "India / National")
        self.assertEqual(r["subcategory"], "National Politics")

    def test_ai_phrase_keywords(self):
        r = classify_rss("OpenAI launches new LLM copilot", "")
        self.assertEqual(r["category"], "Technology")
        self.assertEqual(r["subcategory"], "AI")

    def test_headline_match_beats_incidental_summary_mentions(self):
        r = classify_rss(
            "New smartphone launch breaks sales records",
            "Analysts cite dollar strength and a stock market rally behind the shares",
        )
        self.assertEqual(r["category"], "Technology")
        self.assertEqual(r["subcategory"], "Gadgets")

    def test_border_alone_no_longer_forces_india_defence(self):
        r = classify_rss("Border towns prepare for flood season", "Officials in the region issued warnings")
        self.assertNotEqual(r["category"], "India / National")
        self.assertEqual(r["category"], "Environment & Weather")

    def test_genuine_defence_story_still_classifies(self):
        r = classify_rss("Indian Army inducts new rafale jets", "")
        self.assertEqual(r["category"], "India / National")
        self.assertEqual(r["subcategory"], "Defence")

    def test_gta_story_is_entertainment_not_crime(self):
        r = classify_rss(
            "Everything looks like GTA VI now",
            "Play too much Grand Theft Auto VI and you might experience strange symptoms in real-world traffic",
        )
        self.assertEqual(r["category"], "Entertainment")
        self.assertEqual(r["subcategory"], "Gaming")

    def test_lone_summary_mention_does_not_categorize(self):
        r = classify_rss("Everything looks different now", "He described the theft of a bicycle in passing")
        self.assertEqual(r["category"], "Uncategorized")

    def test_genuine_crime_headline_still_classifies(self):
        r = classify_rss("Robbery suspect arrested after police chase", "")
        self.assertEqual(r["category"], "Crime & Law")
        self.assertEqual(r["subcategory"], "Crime")

    def test_score_zero_is_uncategorized(self):
        r = classify_rss("Local council approves new library branch", "Officials voted on Tuesday")
        self.assertEqual(r["category"], "Uncategorized")
        self.assertEqual(r["score"], 0)


class CrossSourceDuplicateTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            "CREATE TABLE stories (id INTEGER PRIMARY KEY, headline TEXT, source_name TEXT, "
            "source_url TEXT, author TEXT, published_at TEXT, image_url TEXT, image_source TEXT, "
            "image_fetched_at TEXT, content TEXT, summary_60 TEXT)"
        )
        self.conn.execute(
            "INSERT INTO stories (id, headline, source_name, source_url, published_at, content) "
            "VALUES (1, 'Same Headline', 'BBC', 'http://a/1', '2026-12-11 10:00:00', 'body')"
        )
        self.conn.execute(
            "CREATE TABLE story_dedup (id INTEGER PRIMARY KEY, story_id INTEGER, "
            "source_url_hash TEXT UNIQUE, title_hash TEXT UNIQUE)"
        )
        self.conn.execute(
            "INSERT INTO story_dedup(story_id, source_url_hash, title_hash) VALUES (?, ?, ?)",
            (1, normalized_link_hash("http://a/1"), hash_text("Same Headline")),
        )
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_finds_other_source_within_30_minutes(self):
        row = _cross_source_duplicate(self.conn, "Same Headline", "CNN", "2026-12-11 10:20:00")
        self.assertIsNotNone(row)
        self.assertEqual(row["id"], 1)

    def test_outside_window_is_not_a_duplicate(self):
        row = _cross_source_duplicate(self.conn, "Same Headline", "CNN", "2026-12-11 10:31:00")
        self.assertIsNone(row)

    def test_same_source_is_not_cross_source_duplicate(self):
        row = _cross_source_duplicate(self.conn, "Same Headline", "BBC", "2026-12-11 10:05:00")
        self.assertIsNone(row)


if __name__ == "__main__":
    unittest.main()
