"""Regression test suite for Wordds bug fixes and API contracts."""

from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import database  # noqa: E402
import main  # noqa: E402
from summarization import MockSummarizer  # noqa: E402


class WorddsTests(unittest.TestCase):
    """Verify backend endpoints, concurrency fixes, analysis isolation, and UI assets."""

    def setUp(self) -> None:
        self._orig_db_path = database.DB_PATH
        self._tmp = tempfile.TemporaryDirectory(prefix="businessnews_test_")
        self.db_path = Path(self._tmp.name) / "test.db"
        database.DB_PATH = str(self.db_path)
        database.init_app_db()
        self._seed_sample_stories()
        # Write endpoints require X-Admin-Token == $ADMIN_TOKEN (fail-closed
        # when unset); authenticate the test client for POST calls.
        self._env_patch = patch.dict(os.environ, {"ADMIN_TOKEN": "test-admin-token"})
        self._env_patch.start()
        self.client = TestClient(main.app, headers={"X-Admin-Token": "test-admin-token"})

    def tearDown(self) -> None:
        self._env_patch.stop()
        database.DB_PATH = self._orig_db_path
        self._tmp.cleanup()

    def _seed_sample_stories(self) -> None:
        with closing(database.get_connection()) as conn:
            cat_id = conn.execute("SELECT id FROM categories WHERE slug = 'markets-investing'").fetchone()[0]
            ind_id = conn.execute("SELECT id FROM industries WHERE slug = 'borrowing-cost-credit-access'").fetchone()[0]
            dim_id = conn.execute("SELECT id FROM impact_dimensions WHERE slug = 'economic-conditions'").fetchone()[0]

            stories = [
                (
                    "Central bank (RBI) signals rate pause for lenders",
                    (
                        "Central bank officials kept benchmark borrowing rates unchanged this quarter, "
                        "signalling that lenders may maintain current loan pricing while they assess inflation "
                        "and economic activity. The decision affects households, businesses and financial "
                        "institutions that depend on credit, and markets will watch upcoming policy statements "
                        "for clues about future rate changes."
                    ),
                    "https://example.com/rbi-rate-pause",
                    "Example Wire",
                    "2026-12-01 09:00:00",
                    "",  # Empty content to exercise lazy fetch path
                    '["borrowing-cost-credit-access"]',
                ),
                (
                    "Harbinger manufacturing expands steel output",
                    "Steel production grew across regional plants with higher demand.",
                    "https://example.com/harbinger-steel",
                    "Industry Daily",
                    "2026-12-01 08:00:00",
                    (
                        "Harbinger manufacturing announced new steel capacity today. "
                        "Company executives reported strong demand and lower energy costs. "
                        "Investors expect steady margins despite supply chain risks."
                    ),
                    '["input-cost-margin-squeeze"]',
                ),
                (
                    "Startup cloud platform launches enterprise AI tools",
                    "",  # Missing summary_60 to test /summarize-all
                    "https://example.com/cloud-ai-tools",
                    "Tech Press",
                    "2026-12-01 07:00:00",
                    "",  # Empty content too (triggers ensure_story_content inside summarize-all)
                    '["build-cost-tech-obsolescence"]',
                ),
                (
                    "Dairy cooperative reports record milk harvest",
                    "Local dairy farmers saw strong seasonal output.",
                    "https://example.com/dairy-harvest",
                    "Agri News",
                    "2026-12-01 06:00:00",
                    "Regional dairy cooperatives recorded higher milk collection following favorable rain.",
                    '["supply-continuity-lead-time"]',
                ),
            ]

            for idx, (headline, summary, url, source, pub, content, impact_tags) in enumerate(stories, start=1):
                conn.execute(
                    """INSERT INTO stories
                       (id, headline, summary_60, source_url, source_name, published_at,
                        content, impact_tags, moderation_status)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'approved')""",
                    (idx, headline, summary, url, source, pub, content, impact_tags),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO story_categories (story_id, category_id) VALUES (?, ?)",
                    (idx, cat_id),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO story_industries (story_id, industry_id) VALUES (?, ?)",
                    (idx, ind_id),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO story_impact_tags (story_id, dimension_id) VALUES (?, ?)",
                    (idx, dim_id),
                )
            conn.commit()

    def test_system_and_frontend_assets(self) -> None:
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})
        app_resp = self.client.get("/app")
        self.assertEqual(app_resp.status_code, 200)
        self.assertIn("/assets/styles.css", app_resp.text)
        self.assertIn("/assets/app.js", app_resp.text)
        # Final Wordds shell: Feed / Projects / Search navigation and PWA assets.
        self.assertIn('data-action="feed"', app_resp.text)
        self.assertIn('data-action="projects"', app_resp.text)
        self.assertIn('data-action="search"', app_resp.text)
        self.assertIn("manifest.webmanifest", app_resp.text)
        self.assertNotIn('id="topicList"', app_resp.text)
        self.assertNotIn('id="notesToggle"', app_resp.text)

        css_resp = self.client.get("/assets/styles.css")
        self.assertEqual(css_resp.status_code, 200)
        # Final light-only token palette.
        self.assertIn("--white:#FFFFFF", css_resp.text)
        self.assertIn("--black:#000000", css_resp.text)
        self.assertIn("--dot:#1E40AF", css_resp.text)
        self.assertNotIn("linear-gradient", css_resp.text)

        js_resp = self.client.get("/assets/app.js")
        self.assertEqual(js_resp.status_code, 200)
        self.assertNotIn("specific.map", js_resp.text)
        self.assertNotIn("&#9660;", js_resp.text)

    def test_word_boundary_search_handles_punctuation(self) -> None:
        resp = self.client.get("/stories", params={"q": "rbi"})
        self.assertEqual(resp.status_code, 200)
        rows = resp.json()
        self.assertEqual([r["id"] for r in rows], [1])

    def test_single_story_endpoint_hydrates_lists(self) -> None:
        resp = self.client.get("/stories/1")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIsInstance(data["tags"], list)
        self.assertEqual(data["impact_tags"], ["borrowing-cost-credit-access"])
        self.assertEqual(data["impact_dims"], ["economic-conditions"])

    def test_summarize_all_does_not_deadlock_or_duplicate(self) -> None:
        fake_text = (
            "The cloud startup launched new enterprise AI tools today. "
            "Customers in finance and retail adopted the platform to cut operating costs."
        )
        with patch("ingestion.extract_article_text", return_value=fake_text):
            r1 = self.client.post("/summarize-all")
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r1.json()["summarized"], 1)

            # Single-story re-summarize updates existing article_summaries row instead of duplicating.
            r2 = self.client.post("/summarize/3")
            self.assertEqual(r2.status_code, 200)

        with closing(database.get_connection()) as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM article_summaries WHERE story_id = 3"
            ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_connect_dots_and_nine_dot_do_not_collide(self) -> None:
        with patch("ingestion.extract_article_text", return_value="Central bank RBI kept rates unchanged at 6.5 percent for lenders."):
            cd_resp = self.client.post("/api/stories/connect-dots", json=[1, 2, 3, 4])
            self.assertEqual(cd_resp.status_code, 200)
            cd_data = cd_resp.json()
            self.assertEqual(cd_data["story_count"], 4)
            # Outlier story 4 should not be forced into a connection
            self.assertIn(4, cd_data["unconnected"])
            self.assertTrue(all("range" not in chance for chance in cd_data["chances"]))
            self.assertTrue(all("%" not in chance["text"] for chance in cd_data["chances"]))

            # 9-dot GET for story 1 must still 404 before 9-dot is run (not return Connect-the-Dots!)
            before = self.client.get("/api/stories/1/analysis")
            self.assertEqual(before.status_code, 404)

            nine_resp = self.client.post("/api/stories/1/analyse-9dot")
            self.assertEqual(nine_resp.status_code, 200)
            nine_data = nine_resp.json()
            self.assertEqual(len(nine_data["dots"]), 9)
            self.assertEqual(nine_data["version"], 1)

            after = self.client.get("/api/stories/1/analysis")
            self.assertEqual(after.status_code, 200)
            self.assertEqual(len(after.json()["dots"]), 9)

    def test_mock_summarizer_does_not_fall_back_to_headline(self) -> None:
        summarizer = MockSummarizer(max_words=10)
        long_sentence = " ".join(["business"] * 25) + "."
        out = summarizer.summarize("Quarterly earnings rise", long_sentence)
        self.assertEqual(out, "")


if __name__ == "__main__":
    unittest.main()
