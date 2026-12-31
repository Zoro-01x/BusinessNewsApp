"""Phase 4: canonical /story/{id} SSR shell + dynamic sitemap (FastAPI mirror
of functions/_lib/story-ssr.js). Pure-helper tests plus TestClient route
tests against an in-memory stories table.
"""
import sqlite3
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

import routers.system as system_module  # noqa: E402
from main import app  # noqa: E402
from story_ssr import (  # noqa: E402
    parse_story_path,
    render_sitemap,
    render_story_shell,
)

TEMPLATE = (Path(__file__).resolve().parent.parent.parent / "frontend" / "index.html").read_text(
    encoding="utf-8"
)

STORY = {
    "id": 42,
    "headline": "RBI flags AI vendor concentration risk for banks",
    "summary_60": (
        "The RBI warned banks that growing dependence on a handful of AI vendors "
        "could expose multiple lenders to simultaneous disruptions, vulnerabilities "
        "and operational failures across critical systems."
    ),
    "image_url": "http://images.example.com/rbi.jpg?w=1200",
    "source_name": "Reuters",
    "published_at": "2026-12-31 09:30:00",
    "created_at": "2026-12-31 09:31:00",
}


class StorySsrHelperTests(unittest.TestCase):
    def test_parse_story_path(self):
        self.assertEqual(parse_story_path("/story/42"), "42")
        self.assertEqual(parse_story_path("/story/42-rbi-flags-risk"), "42")
        self.assertEqual(parse_story_path("/story/42/"), "42")
        self.assertIsNone(parse_story_path("/stories/42"))
        self.assertIsNone(parse_story_path("/story/abc"))
        self.assertIsNone(parse_story_path("/app"))

    def test_shell_contains_meta_and_prerendered_story(self):
        html = render_story_shell(TEMPLATE, STORY)
        self.assertIn(
            "<title>RBI flags AI vendor concentration risk for banks — wordds.</title>", html
        )
        self.assertIn(
            '<link rel="canonical" href="https://wordds.pages.dev/story/42">', html
        )
        self.assertIn('property="og:title"', html)
        self.assertIn(
            'property="og:image" content="https://images.example.com/rbi.jpg?w=1200"', html
        )
        self.assertIn('name="twitter:card" content="summary_large_image"', html)
        self.assertIn(STORY["headline"], html)
        self.assertIn("The RBI warned banks", html)
        self.assertNotIn("Loading stories…", html)
        self.assertEqual(html.count('property="og:title"'), 1)
        self.assertEqual(html.count('rel="canonical"'), 1)

    def test_shell_escapes_hostile_headline(self):
        html = render_story_shell(TEMPLATE, {**STORY, "headline": "<script>alert(1)</script>"})
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_shell_not_found(self):
        html = render_story_shell(TEMPLATE, None)
        self.assertIn("<title>Story not found — wordds.</title>", html)
        self.assertIn("<h1>Story not found</h1>", html)

    def test_render_sitemap(self):
        body = render_sitemap(
            "https://wordds.pages.dev",
            [{"id": 42, "d": "2026-12-31 09:30:00"}, {"id": 7, "d": "2026-12-30 10:00:00"}],
        )
        self.assertIn("<loc>https://wordds.pages.dev/app</loc>", body)
        self.assertIn(
            "<loc>https://wordds.pages.dev/story/42</loc><lastmod>2026-12-31</lastmod>", body
        )
        self.assertIn(
            "<loc>https://wordds.pages.dev/story/7</loc><lastmod>2026-12-30</lastmod>", body
        )


class StoryPageRouteTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            "CREATE TABLE stories (id INTEGER PRIMARY KEY, headline TEXT, summary_60 TEXT, "
            "image_url TEXT, source_name TEXT, published_at TEXT, created_at TEXT, "
            "moderation_status TEXT)"
        )
        self.conn.execute(
            "INSERT INTO stories VALUES (?, ?, ?, ?, ?, ?, ?, 'approved')",
            (
                STORY["id"], STORY["headline"], STORY["summary_60"], STORY["image_url"],
                STORY["source_name"], STORY["published_at"], STORY["created_at"],
            ),
        )
        self.conn.execute(
            "INSERT INTO stories VALUES (43, 'Pending story', 'pending summary text', "
            "'', '', '', '', 'pending')"
        )
        self.conn.commit()

        @contextmanager
        def fake_db():
            yield self.conn

        self._patcher = patch.object(system_module, "db_connection", fake_db)
        self._patcher.start()
        self.client = TestClient(app, raise_server_exceptions=False)

    def tearDown(self):
        self._patcher.stop()
        self.conn.close()

    def test_story_page_serves_ssr_html(self):
        response = self.client.get("/story/42")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers.get("content-type", ""))
        self.assertIn("default-src 'self'", response.headers.get("content-security-policy", ""))
        body = response.text
        self.assertIn(STORY["headline"], body)
        self.assertIn("The RBI warned banks", body)
        self.assertIn(
            '<link rel="canonical" href="https://wordds.pages.dev/story/42">', body
        )
        self.assertNotIn("Loading stories…", body)

    def test_story_page_slug_variant_and_missing(self):
        self.assertEqual(self.client.get("/story/42-rbi-flags-risk").status_code, 200)
        missing = self.client.get("/story/999")
        self.assertEqual(missing.status_code, 404)
        self.assertIn("Story not found", missing.text)
        pending = self.client.get("/story/43")
        self.assertEqual(pending.status_code, 404)

    def test_sitemap_lists_stories(self):
        response = self.client.get("/sitemap.xml")
        self.assertEqual(response.status_code, 200)
        self.assertIn("/app</loc>", response.text)
        self.assertIn("/story/42</loc><lastmod>2026-12-31</lastmod>", response.text)
        self.assertNotIn("/story/43", response.text)


if __name__ == "__main__":
    unittest.main()
