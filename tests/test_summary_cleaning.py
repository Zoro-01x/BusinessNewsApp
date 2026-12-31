import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from ingestion import clean_rss_article_text
from summarization import MockSummarizer, clean_summary_text, validate_summary_word_count


class SummaryCleaningTests(unittest.TestCase):
    def setUp(self):
        self.headline = "RBI survey: Banks see vendor concentration as major AI risk"
        self.contaminated = (
            self.headline
            + " | Today News View Market Dashboard "
            + self.headline
            + " The RBI flags banks' growing dependence on a handful of AI vendors, "
            + "warning that concentration risks could expose multiple lenders to "
            + "simultaneous disruptions, vulnerabilities and operational failures."
        )

    def test_removes_duplicate_headline_and_publisher_navigation(self):
        cleaned = clean_summary_text(self.contaminated, headline=self.headline)
        self.assertNotIn(self.headline.casefold(), cleaned.casefold())
        self.assertNotIn("Today News View Market Dashboard", cleaned)
        self.assertTrue(cleaned.startswith("The RBI flags"))
        self.assertGreaterEqual(len(cleaned.split()), 25)

    def test_removes_real_publisher_navigation_and_headline_echo(self):
        headline = "Blackstone's global co-head of real estate David Levine on what he's buying now"
        contaminated = (
            "Blackstone's global co-head of real estate on what he's buying now "
            "Skip Navigation Markets Business Investing Tech Politics & Policy "
            "Video Watchlist Investing Club PRO Livestream Menu Key Points "
            "David Levine and Giovanni Cutaia are Blackstone's global co-heads "
            "of real estate. They manage $690 billion in investor assets."
        )
        cleaned = clean_summary_text(contaminated, headline=headline)
        self.assertNotIn("Skip Navigation", cleaned)
        self.assertNotIn("Markets Business Investing", cleaned)
        self.assertNotIn("Key Points", cleaned)
        self.assertTrue(cleaned.startswith("David Levine and Giovanni Cutaia"))

    def test_removes_wired_skip_to_main_content_navigation(self):
        contaminated = (
            "WIRED Skip to main content Comment Loader Save Story Save this story "
            "Comment Loader Save Story Save this story trying to be truly private "
            "online has become a futile endeavor."
        )
        cleaned = clean_summary_text(contaminated)
        self.assertTrue(cleaned.startswith("trying to be truly private online"))
        self.assertNotIn("Comment Loader", cleaned)
        self.assertNotIn("Save this story", cleaned)

    def test_honest_summary_survives_gate_validation(self):
        cleaned = clean_summary_text(self.contaminated, headline=self.headline)
        extended = cleaned + " The warning covers cloud providers, data vendors and software suppliers serving banks across domestic and foreign markets today."
        self.assertEqual(validate_summary_word_count(extended), extended)

    def test_rss_content_cleaner_removes_html_chrome_and_duplicate_headline(self):
        raw = (
            "<nav>Today News View Market Dashboard</nav><h1>" + self.headline
            + "</h1><p>" + self.headline + "</p><p>The RBI flags banks' growing "
            + "dependence on a handful of AI vendors, warning of operational risks.</p>"
        )
        cleaned = clean_rss_article_text(raw, self.headline)
        self.assertNotIn("Today News View Market Dashboard", cleaned)
        self.assertNotIn(self.headline.casefold(), cleaned.casefold())
        self.assertTrue(cleaned.startswith("The RBI flags"))

    def test_extractive_summary_can_be_short_when_source_is_short(self):
        source = (
            "The RBI flags banks' growing dependence on a handful of AI vendors, "
            "warning that concentration risks could expose multiple lenders to "
            "simultaneous disruptions, vulnerabilities and operational failures."
        )
        summary = MockSummarizer().summarize(self.headline, source)
        self.assertTrue(summary)
        self.assertGreaterEqual(len(summary.split()), 25)
        self.assertNotIn(self.headline.casefold(), summary.casefold())


if __name__ == "__main__":
    unittest.main()
