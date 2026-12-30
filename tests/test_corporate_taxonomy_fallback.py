import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from rss_taxonomy import classify_rss


class CorporateTaxonomyFallbackTests(unittest.TestCase):
    def test_ceo_company_and_employee_headlines_classify_as_business(self):
        cases = [
            "Kering CEO's remarks about luxury clients exposes 3 truths",
            "Savji Dholakia's nephews gift 12 BMW cars and gold to employees",
        ]
        for headline in cases:
            with self.subTest(headline=headline):
                result = classify_rss(headline, "")
                self.assertEqual(result["category_slug"], "business-economy")
                self.assertEqual(result["subcategory_slug"], "corporate-business")

    def test_personal_finance_peer_comparison_stays_uncategorized(self):
        result = classify_rss("How do you stack up financially against your peers?", "")
        self.assertEqual(result["category_slug"], "uncategorized")


if __name__ == "__main__":
    unittest.main()
