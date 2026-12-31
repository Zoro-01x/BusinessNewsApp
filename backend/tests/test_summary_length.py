import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from summarization import (
    SUMMARY_MAX_WORDS,
    SUMMARY_MIN_WORDS,
    MockSummarizer,
    clean_summary_text,
    validate_summary_word_count,
)
from ingestion import extract_entry_content


LONG_SOURCE = (
    "Company leaders announced a major expansion across regional manufacturing facilities this morning. "
    "Investors welcomed the plan because demand has strengthened in several important markets. "
    "Management expects new production capacity to support additional customer orders next year. "
    "Suppliers will receive larger contracts while local businesses benefit from hiring. "
    "Analysts said execution risks remain as construction costs and financing conditions change. "
    "Company officials will publish detailed milestones after the board approves final budgets."
)

SHORT_SOURCE = (
    "The company reported stronger quarterly revenue after demand improved. "
    "Executives said hiring will continue through the next financial year."
)


class SummaryLengthTests(unittest.TestCase):
    def setUp(self):
        self.summarizer = MockSummarizer()

    def test_pronoun_led_long_source_is_rejected_by_gate(self):
        source = (
            "He announced a major expansion across regional manufacturing facilities this morning. "
            "Investors welcomed the plan because demand has strengthened in several important markets today. "
            "Management expects new production capacity to support additional customer orders next year. "
            "Suppliers will receive larger contracts while local businesses benefit from hiring plans. "
            "Analysts said execution risks remain as construction costs and financing conditions change."
        )
        self.assertEqual(validate_summary_word_count(source), "")

    def test_limits_configure_55_to_65_words(self):
        self.assertEqual(SUMMARY_MIN_WORDS, 55)
        self.assertEqual(SUMMARY_MAX_WORDS, 65)

    def test_long_source_targets_55_to_65_words(self):
        summary = self.summarizer.summarize("Manufacturing expansion announced", LONG_SOURCE)
        count = len(summary.split())
        self.assertGreaterEqual(count, 55, summary)
        self.assertLessEqual(count, 65, summary)
        self.assertTrue(summary.endswith((".", "!", "?")), summary)
        print(f"LONG_FIXTURE_WORDS={count}")

    def test_short_source_is_not_a_feed_eligible_summary(self):
        summary = self.summarizer.summarize("Company reports growth", SHORT_SOURCE)
        self.assertEqual(summary, "")
        self.assertEqual(validate_summary_word_count(SHORT_SOURCE), "")

    def test_no_fake_period_is_appended_to_unfinished_source(self):
        summary = self.summarizer.summarize("A headline", "This source ends without a complete sentence")
        self.assertEqual(summary, "")

    def test_headline_is_never_used_as_fallback(self):
        self.assertEqual(self.summarizer.summarize("Headline only", ""), "")

    def test_publisher_metadata_is_removed_and_short_excerpt_is_rejected(self):
        fixture = (
            "(Image: Magnific) Sweta Kumari New Delhi 7 min read "
            "Last Updated : Dec 24 2026 | 4:08 PM IST Listen to This Article "
            "WhatsApp has started deploying post-quantum cryptography..."
        )
        cleaned = clean_summary_text(fixture)
        for marker in ("Image:", "min read", "Last Updated", "Listen to This Article"):
            self.assertNotIn(marker.casefold(), cleaned.casefold())
        self.assertEqual(validate_summary_word_count(cleaned), "")

    def test_trailing_ellipsis_tail_is_removed_and_summary_ends_cleanly(self):
        complete = (
            "Business leaders announced a major expansion across several regional manufacturing facilities this morning. "
            "The company expects additional customer orders as demand strengthens across important export markets. "
            "Management said the new capacity will support suppliers, workers, and local businesses next year. "
            "Analysts expect the investment to improve production efficiency and strengthen the company's competitive position."
        )
        cleaned = clean_summary_text(complete + " The announcement was made in his speech....")
        self.assertEqual(cleaned, complete)
        self.assertTrue(cleaned.endswith("."))
        self.assertNotIn("in his speech", cleaned)

    def test_wabetainfo_trailing_ellipsis_fragment_is_removed(self):
        cleaned = clean_summary_text(
            "The company announced a major update for users. WABetaInfo reports that..."
        )
        self.assertNotIn("WABetaInfo", cleaned)
        self.assertTrue(cleaned.startswith("The company announced"))

    def test_quote_led_sentence_is_skipped_for_next_clean_sentence(self):
        quote = '"Senior management are responsible for the company\'s latest decision."'
        clean = "Executives announced a major expansion across regional manufacturing facilities this morning."
        summary = self.summarizer.summarize("Expansion announced", quote + " " + LONG_SOURCE)
        self.assertFalse(summary.startswith('"'))
        self.assertNotIn("Senior management are responsible", summary)
        self.assertTrue(summary.startswith("Company leaders announced") or summary.startswith("Investors welcomed"))

    def test_headline_duplicate_is_not_repeated_as_lead(self):
        summary = self.summarizer.summarize(
            "Company reports stronger quarterly revenue",
            "Company reports stronger quarterly revenue. " + LONG_SOURCE,
        )
        self.assertFalse(summary.startswith("Company reports stronger quarterly revenue."))

    def test_abbreviation_is_preserved_when_splitting_sentences(self):
        sentences = self.summarizer._split_sentences(
            "U.S. companies announced new contracts across several regions. Analysts expect further growth."
        )
        self.assertEqual(len(sentences), 2)
        self.assertTrue(sentences[0].startswith("U.S. companies"))

    def test_near_identical_sentences_are_deduplicated(self):
        repeated = "Company leaders announced a major expansion across regional manufacturing facilities this morning. "
        summary = self.summarizer.summarize("Expansion announced", repeated + repeated + LONG_SOURCE)
        self.assertEqual(summary.count("Company leaders announced a major expansion"), 1)

    def test_validator_trims_overlong_input_at_sentence_boundary(self):
        first = " ".join(["fact"] * 30) + "."
        second = " ".join(["detail"] * 30) + "."
        third = " ".join(["overflow"] * 20) + "."
        result = validate_summary_word_count(f"{first} {second} {third}")
        self.assertEqual(len(result.split()), 60)
        self.assertTrue(result.endswith("."))

    def test_validator_drops_unfinished_tail_without_faking_punctuation(self):
        result = validate_summary_word_count("A complete sentence has enough words. This ending is incomplete")
        self.assertEqual(result, "")

    def test_content_encoded_is_preferred_over_description(self):
        full = "<p>Full RSS article body with detailed reporting.</p>"
        entry = {
            "content": [{"type": "text/html", "value": full}],
            "summary": "Short RSS description.",
            "description": "Alternate short description.",
        }
        self.assertEqual(extract_entry_content(entry), full)

    def test_description_then_summary_are_fallbacks(self):
        self.assertEqual(extract_entry_content({"description": "Description"}), "Description")
        self.assertEqual(extract_entry_content({"summary": "Summary"}), "Summary")


if __name__ == "__main__":
    unittest.main()
