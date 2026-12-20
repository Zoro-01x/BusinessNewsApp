import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from summarization import MockSummarizer, SUMMARY_MAX_WORDS, validate_summary_word_count


class SummaryLengthTests(unittest.TestCase):
    def test_summary_limit_is_strictly_under_sixty_words(self):
        self.assertEqual(SUMMARY_MAX_WORDS, 59)
        summary = " ".join(["fact."] * 60)
        result = validate_summary_word_count(summary)
        self.assertEqual(len(result.split()), 59)

    def test_long_unpunctuated_summary_is_not_stored_as_a_sentence(self):
        summary = " ".join(["fact"] * 60)
        self.assertEqual(validate_summary_word_count(summary), "")

    def test_empty_article_does_not_fall_back_to_headline(self):
        summarizer = MockSummarizer()
        self.assertEqual(summarizer.summarize("A major company announces a deal", ""), "")

    def test_headline_only_output_is_rejected(self):
        headline = "A major company announces a deal"
        self.assertEqual(validate_summary_word_count(headline, headline=headline), "")

    def test_model_error_text_is_rejected(self):
        self.assertEqual(validate_summary_word_count("Summarization error: model unavailable"), "")


if __name__ == "__main__":
    unittest.main()
