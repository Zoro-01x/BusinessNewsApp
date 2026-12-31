"""Cache-header / ETag / filtered-list tests for public GET endpoints.

Run from the backend directory:  python -m unittest discover -s tests -v
Read-only: uses TestClient without lifespan, so the real DB is only read.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402


class CacheHeadersTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_categories_etag_conditional_304(self):
        resp = self.client.get("/categories")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("max-age=300", resp.headers.get("cache-control", ""))
        etag = resp.headers.get("etag")
        self.assertTrue(etag)
        conditional = self.client.get("/categories", headers={"if-none-match": etag})
        self.assertEqual(conditional.status_code, 304)

    def test_stories_cache_control_and_category_pushdown(self):
        resp = self.client.get("/stories?limit=5&categories=business-economy")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("max-age=10", resp.headers.get("cache-control", ""))
        rows = resp.json()
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(row.get("rss_category_slug"), "business-economy")

    def test_stories_search_still_works(self):
        resp = self.client.get("/stories?limit=5&q=squarespace")
        self.assertEqual(resp.status_code, 200)
        rows = resp.json()
        self.assertTrue(rows)
        joined = " ".join((r.get("headline") or "") + " " + (r.get("summary_60") or "") for r in rows).lower()
        self.assertIn("squarespace", joined)

    def test_security_headers_on_html_shell(self):
        resp = self.client.get("/app")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(resp.headers.get("x-frame-options"), "SAMEORIGIN")
        self.assertIn("strict-origin-when-cross-origin", resp.headers.get("referrer-policy", ""))
        self.assertIn("max-age=31536000", resp.headers.get("strict-transport-security", ""))
        csp = resp.headers.get("content-security-policy", "")
        self.assertIn("frame-ancestors 'self'", csp)
        self.assertIn("default-src 'self'", csp)

    def test_robots_txt_and_sitemap_xml(self):
        robots = self.client.get("/robots.txt")
        self.assertEqual(robots.status_code, 200)
        self.assertIn("User-agent: *", robots.text)
        self.assertIn("Sitemap:", robots.text)
        sitemap = self.client.get("/sitemap.xml")
        self.assertEqual(sitemap.status_code, 200)
        self.assertIn("<urlset", sitemap.text)
        self.assertIn("/app", sitemap.text)

    def test_story_connections_long_cache_control(self):
        listing = self.client.get("/stories?limit=1")
        self.assertEqual(listing.status_code, 200)
        rows = listing.json()
        self.assertTrue(rows)
        resp = self.client.get(f"/stories/{rows[0]['id']}/connections")
        self.assertEqual(resp.status_code, 200)
        cache_control = resp.headers.get("cache-control", "")
        self.assertIn("s-maxage=600", cache_control)
        self.assertIn("stale-while-revalidate=86400", cache_control)

    def test_financial_events_no_store(self):
        resp = self.client.get("/financial-events?limit=2")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("cache-control"), "no-store")


if __name__ == "__main__":
    unittest.main()
