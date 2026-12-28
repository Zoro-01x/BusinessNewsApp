import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from reel_patterns import score_relevant_link, validate_factual_claims


class MetadataOnlyRelevanceTests(unittest.TestCase):
    def test_relevance_works_without_content_field_and_explains_direction(self):
        earlier = {
            "id": 23891,
            "headline": "Gold prices fall, raising collateral risks",
            "summary_60": "Gold prices fell sharply, putting pressure on gold-loan collateral values.",
            "rss_category_slug": "markets-finance",
            "rss_subcategory_slug": "banking",
            "tags": ["gold"],
            "impact_tags": ["collateral risk"],
            "published_at": "2026-12-25T10:00:00Z",
        }
        later = {
            "id": 23905,
            "headline": "Gold-loan lenders seek RBI relief after price decline",
            "summary_60": "Lenders seek regulatory relief as falling gold prices pressure collateral values.",
            "rss_category_slug": "markets-finance",
            "rss_subcategory_slug": "banking",
            "tags": ["gold"],
            "impact_tags": ["collateral risk"],
            "published_at": "2026-12-26T10:00:00Z",
        }
        link = score_relevant_link(later, earlier)
        self.assertIsNotNone(link)
        self.assertEqual(link["direction"], "upstream")
        self.assertEqual(link["shared_entity"], "gold")
        self.assertIn("earlier", link["curiosity_reason"].casefold())
        self.assertIn("later", link["curiosity_reason"])
        self.assertIn("fall", link["evidence"])
        self.assertIn("relief", link["evidence"])

    def test_reverse_chronology_labels_later_story_downstream(self):
        earlier = {
            "headline": "RBI announces new gold-loan collateral rules",
            "summary_60": "The RBI announces new rules for gold-loan collateral requirements.",
            "tags": ["RBI", "gold"],
            "impact_tags": ["regulatory compliance"],
            "published_at": "2026-12-25T10:00:00Z",
        }
        later = {
            "headline": "Gold-loan lenders seek relief under RBI rules",
            "summary_60": "Lenders seek relief and warn of higher compliance costs under the rules.",
            "tags": ["RBI", "gold"],
            "impact_tags": ["regulatory compliance"],
            "published_at": "2026-12-26T10:00:00Z",
        }
        link = score_relevant_link(earlier, later)
        self.assertIsNotNone(link)
        self.assertEqual(link["direction"], "downstream")

    def test_keyword_category_and_number_overlap_alone_never_link(self):
        first = {
            "headline": "Banks report higher lending costs of 23888 crore",
            "summary_60": "Banks report changes in lending costs and prices.",
            "rss_category_slug": "markets-finance",
            "rss_subcategory_slug": "banking",
            "published_at": "2026-12-25T10:00:00Z",
        }
        second = {
            "headline": "Banks report higher credit growth of 23888 crore",
            "summary_60": "Banks report changes in credit growth and prices.",
            "rss_category_slug": "markets-finance",
            "rss_subcategory_slug": "banking",
            "published_at": "2026-12-26T10:00:00Z",
        }
        self.assertIsNone(score_relevant_link(first, second))

    def test_source_modality_must_survive_in_23888_hook_and_summary(self):
        source = "Higher nominal GDP growth could boost tax collections for the Centre and states."
        preserved = "Higher nominal GDP growth could boost tax collections for the Centre and states."
        upgraded = "Higher nominal GDP growth will boost tax collections for the Centre and states."
        self.assertEqual(validate_factual_claims(preserved, source), (True, "supported"))
        ok, reason = validate_factual_claims(upgraded, source)
        self.assertFalse(ok)
        self.assertEqual(reason, "modality_downgrade_or_omission:could")

    def test_23873_bnpl_causal_certainty_upgrade_fails(self):
        source = "BNPL grocery purchases could lead to higher prices."
        upgraded = "BNPL grocery purchases are driving higher prices."
        ok, reason = validate_factual_claims(upgraded, source)
        self.assertFalse(ok)
        self.assertIn(reason, {
            "causal_claim_exceeds_source_modality",
            "modality_downgrade_or_omission:could",
        })

    def test_24083_ai_attack_hypothesis_cannot_become_assertion(self):
        source = "An AI attack could crash a central bank's payment system."
        preserved = "An AI attack could crash a central bank's payment system."
        upgraded = "An AI attack will crash a central bank's payment system."
        self.assertEqual(validate_factual_claims(preserved, source), (True, "supported"))
        ok, reason = validate_factual_claims(upgraded, source)
        self.assertFalse(ok)
        self.assertEqual(reason, "modality_downgrade_or_omission:could")


    def test_advertorial_cannot_become_a_relevance_candidate(self):
        sponsored = {
            "id": 100,
            "headline": "Sponsored: Gold lenders seek relief as prices fall",
            "summary_60": "Gold lenders seek relief after falling prices pressure collateral.",
            "rss_category_slug": "markets-finance",
            "rss_subcategory_slug": "banking",
            "published_at": "2026-12-26T10:00:00Z",
        }
        earlier = {
            "id": 101,
            "headline": "Gold prices fall, raising collateral risks",
            "summary_60": "Gold prices fell sharply and raised collateral risk for lenders.",
            "rss_category_slug": "markets-finance",
            "rss_subcategory_slug": "banking",
            "published_at": "2026-12-25T10:00:00Z",
        }
        self.assertIsNone(score_relevant_link(sponsored, earlier))

    def test_modality_is_checked_per_matching_sentence(self):
        source = (
            "Higher nominal GDP growth could boost tax collections. "
            "The report separately discusses state spending."
        )
        claim = (
            "Higher nominal GDP growth will boost tax collections. "
            "The report separately discusses state spending."
        )
        ok, reason = validate_factual_claims(claim, source)
        self.assertFalse(ok)
        self.assertEqual(reason, "modality_downgrade_or_omission:could")



if __name__ == "__main__":
    unittest.main()
