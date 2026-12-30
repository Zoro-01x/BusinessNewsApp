"""UDF-vs-SQL equivalence: the rewritten story queries must match the old
Python function behaviour exactly on the local dataset (stories, search,
date filters). Guards the Turso switch (Turso has no user-defined functions).
"""

import sqlite3
import sys
import unittest
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402
from database import DB_PATH  # noqa: E402
from routers.stories import (
    _default_feed_category_priority, _diversify_feed_rows, _headline_entities,
    _rank_default_feed_rows, sort_key_sql, word_match, word_match_pattern, word_match_sql,
)  # noqa: E402


def py_sort_key(value):
    """The original story_sort_datetime implementation (kept verbatim)."""
    if not value:
        return ""
    text = str(value).strip()
    parsed = None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError, OverflowError):
            return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class StorySqlEquivalenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app, raise_server_exceptions=False)
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        cls.rows = conn.execute(
            "SELECT id, headline, summary_60, source_name, published_at, created_at FROM stories"
        ).fetchall()
        conn.close()

    def test_sort_key_sql_matches_python_for_all_stories(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE t (published_at TEXT, created_at TEXT)")
        for row in self.rows:
            expected = py_sort_key(row["published_at"])
            conn.execute("INSERT INTO t VALUES (?, ?)", (row["published_at"], row["created_at"]))
            got = conn.execute(f"SELECT {sort_key_sql('published_at')}, {sort_key_sql('created_at')} FROM t").fetchone()
            self.assertEqual(got[0], expected, f"published_at {row['id']}: {row['published_at']!r}")
            expected2 = py_sort_key(row["created_at"])
            self.assertEqual(got[1], expected2, f"created_at {row['id']}: {row['created_at']!r}")
            conn.execute("DELETE FROM t")
        conn.close()

    def test_word_match_sql_matches_python(self):
        conn = sqlite3.connect(":memory:")
        conn.create_function("regexp", 2, lambda pat, txt: 1 if txt is not None and __import__("re").search(pat, txt) else 0)
        conn.execute("CREATE TABLE t (headline TEXT, summary_60 TEXT)")
        words = ["rate", "rates", "squarespace", "AI", "bank", "ipo", "rbi", "won't", "co-op", "3.5%"]
        for row in self.rows:
            conn.execute("INSERT INTO t VALUES (?, ?)", (row["headline"], row["summary_60"]))
            for word in words:
                expected = word_match(row["headline"], word) or word_match(row["summary_60"], word)
                sql_expr = " OR ".join(word_match_sql(c) for c in ("headline", "summary_60"))
                got = conn.execute(
                    f"SELECT {sql_expr} FROM t",
                    (word, word_match_pattern(word), word, word_match_pattern(word)),
                ).fetchone()[0]
                self.assertEqual(
                    bool(got), bool(expected),
                    f"row {row['id']} word {word!r}: py={expected} sql={got}",
                )
            conn.execute("DELETE FROM t")
        conn.close()

    def test_endpoint_still_returns_stories_with_nonempty_summaries(self):
        resp = self.client.get("/stories?limit=5")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json())
        self.assertTrue(all((row.get("summary_60") or "").strip() for row in resp.json()))
        self.assertTrue(all(len(row["summary_60"].split()) >= 25 for row in resp.json()))

    def test_headline_entity_extraction_and_two_position_spacing(self):
        self.assertIn("trump", _headline_entities("Trump announces a new policy"))
        rows = [
            {"headline": "Trump announces policy", "rss_category_slug": "technology"},
            {"headline": "Modi meets industry leaders", "rss_category_slug": "india-national"},
            {"headline": "Trump faces another challenge", "rss_category_slug": "world-international"},
            {"headline": "Markets rise after results", "rss_category_slug": "markets-finance"},
        ]
        selected = _diversify_feed_rows(rows, 4)
        self.assertEqual([row["headline"] for row in selected], [
            "Trump announces policy", "Modi meets industry leaders", "Markets rise after results"
        ])

    def test_default_feed_ranks_older_business_above_fresher_india_greeting(self):
        rows = [
            {
                "id": 1,
                "headline": "PM Modi extends Christmas greetings, wishes happiness and joy for all",
                "rss_category_slug": "india-national",
                "rss_subcategory_slug": "national-politics",
                "published_at": "2026-12-25 08:30:00",
                "created_at": "2026-12-25 08:30:00",
            },
            {
                "id": 2,
                "headline": "Indian manufacturers announce new export orders and business expansion",
                "rss_category_slug": "business-economy",
                "rss_subcategory_slug": "economy-gdp",
                "published_at": "2026-12-25 07:45:00",
                "created_at": "2026-12-25 07:45:00",
            },
        ]
        ranked = _rank_default_feed_rows(rows)
        self.assertEqual(ranked[0]["rss_category_slug"], "business-economy")
        self.assertEqual(ranked[0]["headline"], rows[1]["headline"])

    def test_default_feed_category_priority_uses_taxonomy_slugs(self):
        slugs = [
            ("business-economy", "economy-gdp"),
            ("markets-finance", "stocks"),
            ("technology", "ai"),
            ("india-national", "national-politics"),
            ("world-international", "us"),
            ("other-category", "other-subcategory"),
            ("business-economy", "startups"),
        ]
        priorities = [
            _default_feed_category_priority({
                "rss_category_slug": category,
                "rss_subcategory_slug": subcategory,
            })
            for category, subcategory in slugs
        ]
        self.assertEqual(priorities, [0, 1, 2, 3, 4, 5, 2])

    def test_world_cap_yields_to_non_world_when_available(self):
        rows = [
            {"headline": f"World report {i}", "rss_category_slug": "world-international"}
            for i in range(3)
        ] + [
            {"headline": f"Indian company {i}", "rss_category_slug": "business-economy"}
            for i in range(4)
        ]
        selected = _diversify_feed_rows(rows, 5)
        self.assertLessEqual(
            sum(row["rss_category_slug"] == "world-international" for row in selected[:5]), 1
        )
        self.assertEqual(len(selected), 5)

    def test_india_cap_yields_to_four_business_markets_tech_candidates(self):
        rows = [
            {"headline": "PM Modi shares greetings", "rss_category_slug": "india-national"},
            {"headline": "Business earnings report one", "rss_category_slug": "business-economy"},
            {"headline": "Markets report two", "rss_category_slug": "markets-finance"},
            {"headline": "Technology report three", "rss_category_slug": "technology"},
            {"headline": "Business report four", "rss_category_slug": "business-economy"},
            {"headline": "India state report two", "rss_category_slug": "india-national"},
        ]
        selected = _diversify_feed_rows(rows, 5)
        self.assertLessEqual(
            sum(row["rss_category_slug"] == "india-national" for row in selected[:5]), 1
        )
        self.assertEqual(len(selected), 5)

    def test_search_endpoint_supports_prefix_matching(self):
        exact = self.client.get("/stories?limit=50&q=squarespace").json()
        prefix = self.client.get("/stories?limit=50&q=squarespac").json()
        self.assertTrue(exact)
        self.assertTrue(prefix)

    def test_invalid_calendar_date_returns_422(self):
        response = self.client.get("/stories?date_from=2026-13-45")
        self.assertEqual(response.status_code, 422)

    def test_sort_oldest_is_server_side(self):
        newest = self.client.get("/stories?limit=10&sort=newest").json()
        oldest = self.client.get("/stories?limit=10&sort=oldest").json()
        self.assertTrue(newest)
        self.assertTrue(oldest)
        self.assertNotEqual([row["id"] for row in newest], [row["id"] for row in oldest])

    def test_pagination_pages_are_disjoint_full_and_carry_headers(self):
        page0 = self.client.get("/stories?limit=10&offset=0")
        page1 = self.client.get("/stories?limit=10&offset=10")
        self.assertEqual(page0.status_code, 200)
        self.assertEqual(page1.status_code, 200)
        rows0, rows1 = page0.json(), page1.json()
        self.assertEqual(len(rows0), 10)
        self.assertEqual(len(rows1), 10)
        ids0 = [row["id"] for row in rows0]
        ids1 = [row["id"] for row in rows1]
        self.assertEqual(len(set(ids0) & set(ids1)), 0, "pages must be disjoint")
        self.assertGreater(int(page0.headers["x-total-count"]), 20)
        self.assertEqual(page0.headers["x-feed-offset"], "0")
        self.assertEqual(page1.headers["x-feed-offset"], "10")
        self.assertEqual(page0.headers["x-feed-limit"], "10")
        self.assertGreaterEqual(int(page1.headers["x-feed-processed-count"]), 20)

    def test_saved_id_filter_returns_only_requested_stories(self):
        first = self.client.get("/stories?limit=1").json()
        self.assertTrue(first)
        story_id = first[0]["id"]
        filtered = self.client.get(f"/stories?limit=10&ids={story_id}").json()
        self.assertEqual([row["id"] for row in filtered], [story_id])
        self.assertEqual(self.client.get("/stories?limit=10&ids=").json(), [])


if __name__ == "__main__":
    unittest.main()
