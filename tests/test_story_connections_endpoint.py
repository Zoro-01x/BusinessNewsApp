"""Tests for the public Matchmaker connections endpoint."""

import asyncio
from contextlib import contextmanager
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from routers.stories import get_story_connections


class StoryConnectionsEndpointTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """CREATE TABLE stories (
                id INTEGER PRIMARY KEY,
                headline TEXT,
                summary_60 TEXT,
                source_url TEXT,
                source_name TEXT,
                published_at TEXT,
                created_at TEXT,
                image_url TEXT,
                moderation_status TEXT,
                impact_dim_slugs TEXT,
                tags TEXT,
                impact_tags TEXT,
                rss_category_slug TEXT
            )"""
        )
        self.conn.execute(
            """CREATE TABLE story_connections (
                id INTEGER PRIMARY KEY,
                from_story_id INTEGER,
                to_story_id INTEGER,
                why_it_matters_hook TEXT,
                shared_force TEXT,
                relationship_type TEXT,
                hedge_level TEXT,
                created_at TEXT
            )"""
        )
        self.conn.executemany(
            """INSERT INTO stories
               (id, headline, summary_60, source_url, source_name, published_at,
                created_at, image_url, moderation_status, rss_category_slug)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (1, "Google Gemini AI code breach", "Current summary with enough useful words.", "https://example.com/1", "Source A", "2026-12-30", "2026-12-30", None, "approved", "technology"),
                (2, "Nvidia AI chip supply chain faces delays", "An approved story with useful supporting detail.", "https://example.com/2", "Source B", "2026-12-29", "2026-12-29", None, "approved", "technology"),
                (3, "Microsoft cloud price increase affects enterprise buyers", "Another approved story with useful supporting detail.", "https://example.com/3", "Source C", "2026-12-28", "2026-12-28", None, "approved", "technology"),
                (4, "Netflix new movie release", "This story is not public yet and must stay hidden.", "https://example.com/4", "Source D", "2026-12-27", "2026-12-27", None, "pending", "entertainment"),
            ],
        )
        self.conn.executemany(
            """INSERT INTO story_connections
               (id, from_story_id, to_story_id, why_it_matters_hook, shared_force,
                relationship_type, hedge_level, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (1, 1, 2, "This may change a supplier's pricing decision.", "Input costs", "possible", "possible", "2026-12-30"),
                (2, 3, 1, "This affects how operators plan inventory.", "Supply constraints", "implied", "implied", "2026-12-29"),
                (3, 1, 4, "Pending story must not be shown.", "Unknown", "possible", "possible", "2026-12-28"),
            ],
        )
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_mixes_incoming_and_outgoing_approved_connections(self):
        @contextmanager
        def fake_db():
            yield self.conn

        with patch("routers.stories.db_connection", fake_db):
            rows = asyncio.run(get_story_connections(1))

        self.assertEqual([row["id"] for row in rows], [2, 3])
        self.assertEqual(
            [row["why_it_matters_hook"] for row in rows],
            [
                "This may change a supplier's pricing decision.",
                "This affects how operators plan inventory.",
            ],
        )
        self.assertTrue(all("direction" not in row for row in rows))

    def test_unknown_or_unapproved_story_returns_404(self):
        from fastapi import HTTPException

        @contextmanager
        def fake_db():
            yield self.conn

        with patch("routers.stories.db_connection", fake_db):
            with self.assertRaises(HTTPException) as error:
                asyncio.run(get_story_connections(999))
        self.assertEqual(error.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
