import unittest

from summarization import clean_summary_text


class SummaryCleaningAuditTests(unittest.TestCase):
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
