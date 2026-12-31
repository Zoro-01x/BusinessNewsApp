"""Batch 3 AI taxonomy + combined classify/summarize tests.

Covers the closed taxonomy (14 locked primaries x 5 subcategories), strict
validation of LLM classification lines, output splitting, the keyword
fallback derivation, JS-mirror parity, and end-to-end SummaryRunBudget
behaviour with a stub provider.
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai_taxonomy import (
    ALL_SUBCATEGORY_SLUGS,
    BUSINESS_PRIMARY_SLUGS,
    LEGACY_SUBCATEGORY_MAP,
    PRIMARY_CATEGORIES,
    SUBCATEGORIES,
    SUBCATEGORY_PARENT,
    classification_prompt_block,
    fallback_subcategories,
    is_business_primary,
    primary_subcategory_slugs,
    split_classification_output,
    validate_classification,
)
from llm_summarization import SummaryRunBudget

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

EXPECTED_PRIMARIES = {
    "business-economy",
    "markets-finance",
    "technology",
    "india-national",
    "world-international",
    "politics-governance",
    "science",
    "health",
    "education-career",
    "sports",
    "entertainment",
    "lifestyle",
    "environment-weather",
    "crime-law",
}

EXPECTED_BUSINESS = {
    "business-economy",
    "markets-finance",
    "technology",
    "india-national",
    "world-international",
    "politics-governance",
}

VALID_60 = (
    "Company leaders announced a regional manufacturing expansion after customer demand strengthened. "
    "The plan adds production capacity and is expected to support new orders from industrial buyers. "
    "Management said suppliers and local contractors will take part in the project. "
    "Workers in the affected facilities may see additional hiring as construction progresses. "
    "The company will publish detailed milestones after its board approves the final budget."
)

ARTICLE = " ".join([VALID_60] * 3)
TITLE = "Expansion announcement details"


class TaxonomyStructureTests(unittest.TestCase):
    def test_fourteen_locked_primaries_and_business_set(self):
        self.assertEqual(set(PRIMARY_CATEGORIES), EXPECTED_PRIMARIES)
        self.assertEqual(set(BUSINESS_PRIMARY_SLUGS), EXPECTED_BUSINESS)
        for slug in EXPECTED_BUSINESS:
            self.assertTrue(is_business_primary(slug))
        self.assertFalse(is_business_primary("sports"))
        self.assertFalse(is_business_primary("uncategorized"))

    def test_five_unique_subcategories_per_primary(self):
        self.assertEqual(set(SUBCATEGORIES), EXPECTED_PRIMARIES)
        total = 0
        for primary, subs in SUBCATEGORIES.items():
            self.assertEqual(len(subs), 5, primary)
            self.assertEqual(len(primary_subcategory_slugs(primary)), 5, primary)
            total += len(subs)
        self.assertEqual(total, 70)
        self.assertEqual(len(ALL_SUBCATEGORY_SLUGS), 70)
        self.assertEqual(len(SUBCATEGORY_PARENT), 70)
        for sub_slug, parent in SUBCATEGORY_PARENT.items():
            self.assertIn(sub_slug, SUBCATEGORIES[parent])

    def test_prompt_block_lists_every_slug(self):
        block = classification_prompt_block()
        for slug in EXPECTED_PRIMARIES:
            self.assertIn(slug, block)
        for slug in ALL_SUBCATEGORY_SLUGS:
            self.assertIn(slug, block)
        self.assertIn("BUSINESS_IMPACT", block)


class ValidateClassificationTests(unittest.TestCase):
    def test_valid_classification(self):
        result = validate_classification(
            "Markets-Finance", ["stocks-markets", "crypto-assets"], "yes"
        )
        self.assertEqual(result["category_slug"], "markets-finance")
        self.assertEqual(result["subcategory_slugs"], ["stocks-markets", "crypto-assets"])
        self.assertTrue(result["business_impact"])

    def test_unknown_primary_rejected(self):
        self.assertIsNone(validate_classification("celebrity-gossip", ["cricket"], "yes"))
        self.assertIsNone(validate_classification("", [], ""))
        self.assertIsNone(validate_classification(None, None, None))

    def test_cross_primary_subcategories_dropped_and_capped(self):
        result = validate_classification(
            "sports",
            ["cricket", "stocks-markets", "football", "cricket", "basketball", "sports-business", "athletes-stories"],
            "no",
        )
        self.assertEqual(
            result["subcategory_slugs"], ["cricket", "football", "sports-business"]
        )
        self.assertFalse(result["business_impact"])

    def test_empty_subcategories_fall_back_to_first(self):
        result = validate_classification("health", ["bogus"], "")
        self.assertEqual(result["subcategory_slugs"], ["diseases-outbreaks"])
        # Default impact for non-business primary with blank token is False.
        self.assertFalse(result["business_impact"])

    def test_business_impact_defaults_to_primary_kind(self):
        self.assertTrue(validate_classification("technology", [], "")["business_impact"])
        self.assertTrue(validate_classification("technology", [], "maybe")["business_impact"])
        self.assertFalse(validate_classification("entertainment", [], "maybe")["business_impact"])


class SplitOutputTests(unittest.TestCase):
    def test_full_block_split(self):
        output = (
            VALID_60
            + "\nCATEGORY: markets-finance\n"
            + "SUBCATEGORIES: stocks-markets, mutual-funds-sips\n"
            + "BUSINESS_IMPACT: yes"
        )
        summary, classification = split_classification_output(output)
        self.assertEqual(summary, VALID_60)
        self.assertEqual(classification["category_slug"], "markets-finance")
        self.assertEqual(
            classification["subcategory_slugs"], ["stocks-markets", "mutual-funds-sips"]
        )
        self.assertTrue(classification["business_impact"])

    def test_summary_only_output_unchanged(self):
        summary, classification = split_classification_output(VALID_60)
        self.assertEqual(summary, VALID_60)
        self.assertIsNone(classification)

    def test_invalid_primary_keeps_summary(self):
        output = VALID_60 + "\nCATEGORY: gossip\nSUBCATEGORIES: cricket\nBUSINESS_IMPACT: yes"
        summary, classification = split_classification_output(output)
        self.assertEqual(summary, VALID_60)
        self.assertIsNone(classification)

    def test_non_string_output(self):
        self.assertEqual(split_classification_output(None), ("", None))
        self.assertEqual(split_classification_output(42), ("", None))


class FallbackSubcategoryTests(unittest.TestCase):
    def test_legacy_mapping_under_same_primary(self):
        self.assertEqual(fallback_subcategories("markets-finance", "stocks"), ["stocks-markets"])
        self.assertEqual(fallback_subcategories("technology", "ai"), ["artificial-intelligence"])
        self.assertEqual(fallback_subcategories("sports", "cricket"), ["cricket"])

    def test_mismatched_or_unknown_legacy_uses_first_subcategory(self):
        # spacetech maps to space-exploration (science); under technology the
        # fallback must still return a technology subcategory.
        result = fallback_subcategories("technology", "spacetech")
        self.assertEqual(result, ["artificial-intelligence"])
        self.assertEqual(fallback_subcategories("health", "nonsense"), ["diseases-outbreaks"])

    def test_unknown_primary_returns_empty(self):
        self.assertEqual(fallback_subcategories("uncategorized", "stocks"), [])
        self.assertEqual(fallback_subcategories("", "stocks"), [])

    def test_every_legacy_target_exists(self):
        for legacy, mapped in LEGACY_SUBCATEGORY_MAP.items():
            self.assertIn(mapped, ALL_SUBCATEGORY_SLUGS, legacy)


class JsParityTests(unittest.TestCase):
    def test_frontend_taxonomy_mirror_slugs_match(self):
        path = REPO_ROOT / "frontend" / "lib" / "ai-taxonomy.mjs"
        text = path.read_text(encoding="utf-8")
        primaries_block = re.search(r'AI_PRIMARY_CATEGORIES=\[(.*?)\];', text, re.S)
        self.assertIsNotNone(primaries_block)
        primary_slugs = set(re.findall(r'slug:"([^"]+)"', primaries_block.group(1)))
        self.assertEqual(primary_slugs, EXPECTED_PRIMARIES)
        parent_block = re.search(r'AI_SUBCATEGORY_PARENT=(\{[^}]*\});', text)
        self.assertIsNotNone(parent_block)
        pairs = dict(re.findall(r'"([^"]+)":"([^"]+)"', parent_block.group(1)))
        self.assertEqual(pairs, dict(SUBCATEGORY_PARENT))

    def test_direct_turso_parent_map_matches(self):
        path = REPO_ROOT / "functions" / "_lib" / "direct-turso.js"
        text = path.read_text(encoding="utf-8")
        parent_block = re.search(r'AI_SUBCATEGORY_PARENT=(\{[^}]*\});', text)
        self.assertIsNotNone(parent_block)
        pairs = dict(re.findall(r'"([^"]+)":"([^"]+)"', parent_block.group(1)))
        self.assertEqual(pairs, dict(SUBCATEGORY_PARENT))


def _budget(responses):
    queue = list(responses)

    def provider(provider_cfg, key, title, article, correction, timeout):
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return SummaryRunBudget(
        env={"GROQ_API_KEY": "fixture"},
        call_provider=provider,
        article_fetcher=lambda _url: "",
        sleeper=lambda _seconds: None,
    )


class CombinedSummarizeTests(unittest.TestCase):
    def test_valid_block_populates_metadata(self):
        block = (
            "\nCATEGORY: business-economy\n"
            "SUBCATEGORIES: corporate-earnings, trade-policy\n"
            "BUSINESS_IMPACT: yes"
        )
        budget = _budget([VALID_60 + block])
        summary, metadata = budget.summarize(TITLE, ARTICLE, "Fixture", "https://example.com/a")
        self.assertEqual(summary, VALID_60)
        self.assertEqual(metadata["ai_category_slug"], "business-economy")
        self.assertEqual(
            metadata["ai_subcategory_slugs"], ["corporate-earnings", "trade-policy"]
        )
        self.assertTrue(metadata["ai_business_impact"])

    def test_summary_only_response_has_no_ai_metadata(self):
        budget = _budget([VALID_60])
        summary, metadata = budget.summarize(TITLE, ARTICLE, "Fixture", "https://example.com/a")
        self.assertEqual(summary, VALID_60)
        self.assertNotIn("ai_category_slug", metadata)

    def test_invalid_category_keeps_valid_summary(self):
        budget = _budget([VALID_60 + "\nCATEGORY: gossip\nSUBCATEGORIES: cricket\nBUSINESS_IMPACT: yes"])
        summary, metadata = budget.summarize(TITLE, ARTICLE, "Fixture", "https://example.com/a")
        self.assertEqual(summary, VALID_60)
        self.assertNotIn("ai_category_slug", metadata)

    def test_word_count_validated_on_summary_part_only(self):
        words_68 = " ".join(["business"] * 67 + ["grows."])
        block = "\nCATEGORY: technology\nSUBCATEGORIES: artificial-intelligence\nBUSINESS_IMPACT: yes"
        budget = _budget([words_68 + block])
        summary, metadata = budget.summarize(TITLE, ARTICLE, "Fixture", "https://example.com/a")
        self.assertEqual(summary, words_68)
        self.assertEqual(metadata["ai_category_slug"], "technology")


if __name__ == "__main__":
    unittest.main()
