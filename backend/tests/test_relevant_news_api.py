import asyncio
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from unittest.mock import MagicMock, patch

from routers import stories as stories_router


class RelevantNewsDetailApiTest(unittest.IsolatedAsyncioTestCase):
    async def test_detail_response_contains_relevant_news_and_candidate_query_fields(self):
        row = {
            "id": 501, "headline": "RBI changes gold policy", "summary_60": "RBI announces a gold policy change affecting lenders and borrowers across India.",
            "source_url": "https://example.com/501", "image_url": None, "published_at": "2026-12-20 08:00:00",
            "created_at": "2026-12-20 08:00:00", "tags": "[\"RBI\"]", "impact_tags": "[\"policy\"]",
            "rss_category_slug": "markets-finance", "rss_subcategory_slug": "borrowing-cost-credit-access",
            "category_name": "Markets & Finance", "category_slug": "markets-finance", "industry_name": None,
            "industry_slug": None, "impact_dim_slugs": "", "moderation_status": "approved",
        }
        candidate = {"id": 502, "headline": "Gold lenders seek relief", "summary_60": "Gold lenders seek relief after RBI changes policy.",
                     "source_url": "https://example.com/502", "published_at": "2026-12-21 08:00:00",
                     "created_at": "2026-12-21 08:00:00", "tags": "[]", "impact_tags": "[]",
                     "rss_category_slug": "markets-finance", "rss_subcategory_slug": "borrowing-cost-credit-access", "category_name": "Markets & Finance"}
        conn = MagicMock()
        conn.execute.side_effect = [MagicMock(fetchone=MagicMock(return_value=row)), MagicMock(fetchall=MagicMock(return_value=[candidate]))]
        db = MagicMock()
        db.__enter__.return_value = conn
        db.__exit__.return_value = False
        expected = {"upstream": [], "downstream": [{"id": 502, "headline": "Gold lenders seek relief", "published_at": candidate["published_at"], "curiosity_reason": "Earlier policy change; later lender response."}]}
        build_mock = MagicMock(return_value=(expected, {"candidate_count": 1, "rejected_by_reason": {}}))
        with patch.object(stories_router, "db_connection", return_value=db), patch.object(stories_router, "build_relevant_news", build_mock):
            result = await stories_router.get_story(501)
        passed_candidates = build_mock.call_args.args[1]
        self.assertIn("gold", passed_candidates[0]["entities"])
        self.assertEqual(result["relevant_news"], expected["downstream"])
        self.assertEqual(result["relevant_news_meta"]["retention_days"], 15)
        self.assertEqual(result["relevant_news_meta"]["candidate_limit"], 150)
        candidate_sql = conn.execute.call_args_list[1].args[0]
        for field in ("s.tags", "s.impact_tags", "s.published_at", "s.created_at", "s.headline", "s.summary_60", "s.rss_category_slug", "s.rss_subcategory_slug"):
            self.assertIn(field, candidate_sql)
        self.assertIn("LIMIT 150", candidate_sql)


if __name__ == "__main__":
    unittest.main()
