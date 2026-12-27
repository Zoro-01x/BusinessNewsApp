import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from editorial_quality import classify_business_feed, has_caveat_ending, is_speculation_or_ad


class EditorialQualityTests(unittest.TestCase):
    def test_advertorial_personal_advice_lifestyle_and_sports_are_downranked(self):
        cases = [
            ("How to Choose a Personal Loan: Compare Interest, EMI, Fees and Foreclosure Terms",
             "https://www.business-standard.com/content/specials/how-to-choose-a-personal-loan.html",
             "advertorial"),
            ("My husband and I left Sacramento for a beach town in Portugal. We've cut our living costs dramatically.",
             "https://example.com/lifestyle/portugal-move",
             "lifestyle"),
            ("Despite making over $200,000 a year, many NFL referees still hold full-time jobs",
             "https://example.com/sports/nfl-referees",
             "sports"),
        ]
        for title, url, reason in cases:
            result = classify_business_feed(title, "", url, "business-economy", "")
            self.assertFalse(result["eligible"])
            self.assertEqual(result["reason"], reason)
            self.assertEqual(result["priority"], 99)

    def test_real_business_story_is_not_filtered_by_generic_money_words(self):
        result = classify_business_feed(
            "RBI changes risk weights for unsecured personal loans",
            "Banks must hold additional capital for certain loans.",
            "https://example.com/business/rbi-loans",
            "business-economy", "rbi-banking",
        )
        self.assertTrue(result["eligible"])

    def test_caveat_endings_are_detected(self):
        self.assertTrue(has_caveat_ending("The regulator has sought views. The requested relief is not yet approved."))
        self.assertFalse(has_caveat_ending("The regulator has sought views. Lenders now await the RBI's next decision."))

    def test_speculation_is_the_only_non_ad_caveat_exception(self):
        self.assertTrue(is_speculation_or_ad("One bank's 10 wild predictions for 2027", "A hypothetical scenario imagines a move."))
        self.assertFalse(is_speculation_or_ad("RBI seeks views on a rule change", "The regulator has not approved the proposal."))


if __name__ == "__main__":
    unittest.main()
