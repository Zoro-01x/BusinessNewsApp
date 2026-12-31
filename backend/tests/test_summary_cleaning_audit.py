import unittest

from summarization import clean_summary_text


class SummaryCleaningAuditTests(unittest.TestCase):
    def test_strips_editorial_breadcrumb_leak(self):
        cleaned = clean_summary_text(
            "Editorial Comment - Business Standard Home / Opinion / The RBI warned banks about vendor concentration risks in a detailed circular on Friday.",
            "",
        )
        self.assertTrue(cleaned.startswith("The RBI warned banks"), cleaned)

    def test_strips_generic_breadcrumb_trail(self):
        cleaned = clean_summary_text(
            "Business / Markets / Stocks The company reported stronger quarterly revenue across all regions.",
            "",
        )
        self.assertTrue(cleaned.startswith("The company reported"), cleaned)

    def test_breadcrumb_strip_leaves_normal_sentence_start(self):
        cleaned = clean_summary_text(
            "The company reported stronger quarterly revenue across all regions. Markets welcomed the results.",
            "",
        )
        self.assertTrue(cleaned.startswith("The company reported"), cleaned)

    def test_removes_audited_illustration_credit(self):
        self.assertEqual(
            clean_summary_text("Illustration: Binay Sinha The company reported stronger revenue.", ""),
            "The company reported stronger revenue.",
        )

    def test_removes_matching_author_byline(self):
        self.assertEqual(
            clean_summary_text("Subrata Panda Japan's SMFG confirmed plans.", "Subrata Panda"),
            "Japan's SMFG confirmed plans.",
        )

    def test_removes_known_byline_when_author_metadata_missing(self):
        self.assertEqual(
            clean_summary_text("Subrata Panda Japan's SMFG confirmed plans."),
            "Japan's SMFG confirmed plans.",
        )
