import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import publish_snapshot as ps

RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>Example</title>
<item><title>Company revenue rises sharply</title>
<link>https://example.com/a?utm_source=rss</link>
<description>&lt;p&gt;Revenue rose as demand improved across regions and hiring stayed steady through the quarter for the company and its suppliers in India.&lt;/p&gt;</description>
<pubDate>Thu, 31 Dec 2026 23:00:00 GMT</pubDate></item>
<item><title>Company revenue rises sharply</title>
<link>https://example.com/b</link>
<description>Duplicate headline from another feed entry with enough descriptive words included here.</description>
<pubDate>Thu, 31 Dec 2026 22:00:00 GMT</pubDate></item>
<item><title>Old story</title><link>https://example.com/old</link>
<description>Too old to include in the snapshot window at all.</description>
<pubDate>Mon, 01 Dec 2026 10:00:00 GMT</pubDate></item>
</channel></rss>"""


class PublishSnapshotTest(unittest.TestCase):
    def test_parse_feed_shape_ids_and_age_window(self):
        now = datetime(2027, 1, 1, tzinfo=timezone.utc)
        stories = ps.parse_feed(RSS, "Example", "business-economy", now)
        self.assertEqual(len(stories), 2)  # old story dropped
        first = stories[0]
        self.assertEqual(first["source_url"], "https://example.com/a")  # utm stripped
        self.assertGreaterEqual(first["id"], ps.ID_BASE)
        self.assertEqual(first["category_name"], "Business & Economy")
        self.assertNotIn("<p>", first["summary_60"])
        self.assertLessEqual(len(first["summary_60"].split()), 61)

    def test_dedupe_by_title_and_stable_id(self):
        now = datetime(2027, 1, 1, tzinfo=timezone.utc)
        stories = ps.dedupe(ps.parse_feed(RSS, "Example", "business-economy", now))
        self.assertEqual(len(stories), 1)
        self.assertEqual(ps.story_id("https://example.com/a"), ps.story_id("https://example.com/a"))

    def test_excerpt_without_text_is_empty_not_placeholder(self):
        self.assertEqual(ps.excerpt("", "Headline", "Example"), "")


if __name__ == "__main__":
    unittest.main()


def story(headline, url, summary="A real excerpt with enough words to count as a summary here."):
    return {"id": ps.story_id(url), "headline": headline,
            "source_url": url, "summary_60": summary}


class NearDuplicateTest(unittest.TestCase):
    def test_reworded_same_story_deduped_keeping_newest(self):
        stories = [
            story("Trump says 'nothing imminent' on Iran", "https://example.com/new"),
            story("No imminent Iran strikes: Trump", "https://example.com/old"),
            story("Sensex closes higher as banks rally", "https://example.com/other"),
        ]
        out = ps.dedupe(stories)
        self.assertEqual([s["source_url"] for s in out],
                         ["https://example.com/new", "https://example.com/other"])

    def test_avalanche_rewording_deduped(self):
        stories = [
            story("J&K avalanche tragedy: 31 killed, over 25 trapped in Gurez",
                  "https://example.com/a"),
            story("31 killed, 25 feared trapped in J&K avalanche",
                  "https://example.com/b"),
        ]
        self.assertEqual(len(ps.dedupe(stories)), 1)

    def test_templated_promo_headlines_are_not_duplicates(self):
        stories = [
            story("Squarespace Promo Codes: 20% Off in January 2027", "https://example.com/1"),
            story("Whoop Promo Codes: 20% Off This January 2027", "https://example.com/2"),
            story("Peacock Promo Codes: 40% Off January 2027", "https://example.com/3"),
        ]
        self.assertEqual(len(ps.dedupe(stories)), 3)

    def test_distinct_stories_sharing_a_topic_survive(self):
        stories = [
            story("RBI keeps repo rate unchanged at 5.5 percent", "https://example.com/1"),
            story("RBI imposes penalty on cooperative bank for KYC lapses",
                  "https://example.com/2"),
        ]
        self.assertEqual(len(ps.dedupe(stories)), 2)

    def test_exact_url_dedup_after_canonicalisation(self):
        # parse_feed canonicalises (utm/fragment/trailing slash stripped);
        # dedupe then drops the exact-URL repeat even if reheadlined.
        self.assertEqual(
            ps.canonical_url("https://Example.com/a/?utm_source=rss#top"),
            "https://example.com/a")
        stories = [
            story("Company revenue rises sharply", "https://example.com/a"),
            story("Revenue jumps at company", "https://example.com/a"),
        ]
        self.assertEqual(len(ps.dedupe(stories)), 1)

    def test_richer_excerpt_replaces_fallback_copy(self):
        thin = story("31 killed, 25 feared trapped in J&K avalanche",
                     "https://example.com/thin",
                     summary="Headline from Example. Open the original article "
                             "for the full story.")
        rich = story("J&K avalanche tragedy: 31 killed, over 25 trapped in Gurez",
                     "https://example.com/rich",
                     summary=" ".join(["Rescue teams reached the buried village "
                                        "and pulled survivors from deep snow."] * 3))
        out = ps.dedupe([thin, rich])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["source_url"], "https://example.com/rich")

    def test_newest_wins_when_both_excerpts_are_real(self):
        stories = [
            story("Trump says 'nothing imminent' on Iran", "https://example.com/new",
                  summary=" ".join(["word"] * 20)),
            story("No imminent Iran strikes: Trump", "https://example.com/old",
                  summary=" ".join(["word"] * 50)),
        ]
        out = ps.dedupe(stories)
        self.assertEqual(out[0]["source_url"], "https://example.com/new")


class SummaryCleaningTest(unittest.TestCase):
    def test_agency_credit_mid_excerpt_removed_sentence_kept(self):
        raw = ("Senators spoke in Washington, DC. Finn Gomez/Getty Images "
               "Lawmakers are eyeing prediction markets over reports of bets.")
        cleaned = ps.clean_summary(raw)
        self.assertNotIn("Getty", cleaned)
        self.assertIn("Washington, DC.", cleaned)
        self.assertIn("Lawmakers are eyeing", cleaned)

    def test_caption_and_credit_prefix_removed(self):
        raw = ("Humane AI Pin Joan Cros/NurPhoto via Getty Images Humane, "
               "founded in 2018, was a startup building an AI wearable.")
        cleaned = ps.clean_summary(raw)
        self.assertTrue(cleaned.startswith("Humane, founded in 2018"))

    def test_credit_list_and_courtesy_credit_removed(self):
        raw = ("Legends we lost this year. Robby Klein/Getty Images for IMDb; "
               "Vinnie Zuffante/Getty Images; Shirlaine Forrest/WireImage/"
               "Getty Images Actors are remembered by fans everywhere.")
        cleaned = ps.clean_summary(raw)
        self.assertNotIn("Getty", cleaned)
        self.assertIn("Actors are remembered", cleaned)
        raw2 = ("It can be challenging. Courtesy of Kristin Hanes I moved "
                "onto a sailboat with my partner and sailed for years.")
        self.assertIn("I moved onto a sailboat", ps.clean_summary(raw2))
        self.assertNotIn("Courtesy", ps.clean_summary(raw2))

    def test_read_more_and_boilerplate_tails_removed(self):
        raw = ("Revenue rose as demand improved across regions this quarter. "
               "Read more: Company results in full. Also read our analysis.")
        self.assertEqual(ps.clean_summary(raw),
                         "Revenue rose as demand improved across regions this quarter.")
        raw2 = ("Profits climbed on strong exports and steady hiring. "
                "The post Company results appeared first on Example News.")
        self.assertNotIn("appeared first", ps.clean_summary(raw2))

    def test_html_entities_and_double_encoded_markup(self):
        raw = "&lt;p&gt;Banks &amp;amp; lenders said it&amp;#39;s a &amp;rsquo;test&amp;rsquo;.&lt;/p&gt;"
        cleaned = ps.clean_summary(raw)
        self.assertNotIn("<p>", cleaned)
        self.assertNotIn("&amp;", cleaned)
        self.assertIn("it's", cleaned)

    def test_truncation_artefacts_removed(self):
        raw = "Markets rallied as investors welcomed the data [...]"
        self.assertEqual(ps.clean_summary(raw),
                         "Markets rallied as investors welcomed the data")

    def test_credit_only_excerpt_is_empty(self):
        out = ps.excerpt("Joan Cros/NurPhoto via Getty Images", "Headline", "Example")
        self.assertEqual(out, "")

    def test_excerpt_caps_at_sentence_boundary_within_60_words(self):
        sentence = " ".join(["word"] * 20) + "."
        raw = " ".join([sentence] * 5)  # 100 words, sentences every 20
        out = ps.excerpt(raw, "Headline", "Example")
        self.assertLessEqual(len(out.split()), 60)
        self.assertTrue(out.endswith("."))
        self.assertNotIn("…", out)

    def test_ordinary_credit_mention_survives(self):
        raw = ("The bank raised its credit growth forecast after deposits "
               "rose for the third straight quarter this year.")
        self.assertEqual(ps.clean_summary(raw), raw)


class RecategoriseTest(unittest.TestCase):
    def test_sports_and_entertainment_leave_business(self):
        self.assertEqual(
            ps.recategorise("business-economy",
                            "Rams Backup QB Suspended For Violating NFL Drug Policy",
                            "https://example.com/a"), "sports")
        self.assertEqual(
            ps.recategorise("business-economy",
                            "Highest-Grossing Movies: Spider-Man Leads Box Office",
                            "https://example.com/b"), "entertainment")
        self.assertEqual(
            ps.recategorise("business-economy",
                            "Celebrity deaths: remembering famous people we lost",
                            "https://example.com/c"), "entertainment")

    def test_climate_leaves_technology(self):
        self.assertEqual(
            ps.recategorise("technology",
                            "Heatwave and wildfire smoke choke the capital",
                            "https://example.com/a"), "environment-weather")
        self.assertEqual(
            ps.recategorise("business-economy",
                            "Cold wave, snowfall and dense fog alert for north India",
                            "https://example.com/b"), "environment-weather")

    def test_business_angle_vetoes_override(self):
        for headline in ("K-Pop Stocks Surge To Close The Year Ahead",
                         "What To Watch In Energy And Climate Finance",
                         "Lakers Finalize Purchase Agreement With New Owner",
                         "Will Hollywood Adopt AI Tools Next Year?",
                         "El Nino set to push up shipping and food prices"):
            self.assertEqual(
                ps.recategorise("business-economy", headline,
                                "https://example.com/x"), "business-economy",
                headline)

    def test_url_section_is_publisher_label(self):
        self.assertEqual(
            ps.recategorise("business-economy", "India win thriller at home",
                            "https://example.com/news/sports/india-win"),
            "sports")
        self.assertEqual(
            ps.recategorise("technology", "A fungus that was actually bread",
                            "https://example.com/science/2026/bread"),
            "science")
        # Slug words deep in the path never count as a section.
        self.assertEqual(
            ps.recategorise("business-economy", "Markets steady ahead of data",
                            "https://example.com/news/markets-steady-sports"),
            "business-economy")

    def test_dedicated_feeds_never_overridden(self):
        self.assertEqual(
            ps.recategorise("science", "Cricket-like insects discovered",
                            "https://example.com/sports/insects"), "science")
        self.assertEqual(
            ps.recategorise("environment-weather", "Box office for nature film",
                            "https://example.com/a"), "environment-weather")

    def test_feed_identity_fragments_tightened(self):
        self.assertEqual(ps.feed_identity("https://feeds.bloomberg.com/technology/news.rss"),
                         ("Bloomberg", "technology"))
        self.assertEqual(ps.feed_identity("https://www.forbes.com/business/feed/"),
                         ("Forbes", "business-economy"))


class AgencyNameInProseTest(unittest.TestCase):
    def test_bare_agency_name_in_prose_survives(self):
        raw = ("Reuters reported that profits rose sharply this quarter as "
               "exports recovered and hiring stayed steady across regions.")
        self.assertEqual(ps.clean_summary(raw), raw)
        raw2 = ("Business Insider reported that the startup raised new "
                "funding from investors to expand into overseas markets.")
        self.assertEqual(ps.clean_summary(raw2), raw2)


class EtQualityTest(unittest.TestCase):
    def test_headline_only_item_dropped_not_placeholder(self):
        rss = b"""<?xml version="1.0"?><rss version="2.0"><channel>
        <item><title>FMCG grows at its best in seven quarters</title>
        <link>https://economictimes.indiatimes.com/industry/fmcg/articleshow/1.cms</link>
        <pubDate>Sat, 02 Jan 2027 08:00:00 GMT</pubDate></item>
        <item><title>Sebi clears large IPOs for two companies</title>
        <link>https://economictimes.indiatimes.com/markets/ipo/articleshow/2.cms</link>
        <description>Sebi approved IPO plans for two companies together seeking
        Rs 1,500 crore from public investors in the coming months ahead.</description>
        <pubDate>Sat, 02 Jan 2027 08:05:00 GMT</pubDate></item>
        </channel></rss>"""
        now = datetime(2027, 1, 2, 9, tzinfo=timezone.utc)
        stories = ps.parse_feed(rss, "Economic Times", "business-economy", now)
        self.assertEqual(len(stories), 1)
        self.assertNotIn("Headline from", stories[0]["summary_60"])

    def test_same_event_cluster_deduped(self):
        stories = [
            story("US and Israel carry out fresh strikes against Iranian commanders, missile sites, and air defenses", "https://example.com/1"),
            story("US-Israel launch strikes targeting Mojtaba Khamenei, key Iranian sites; Islamic Republic vows retaliation", "https://example.com/2"),
            story("US and Israel launch new strikes on Iran as Middle East war reignites", "https://example.com/3"),
            story("GST collections rise as consumption demand improves", "https://example.com/4"),
        ]
        out = ps.dedupe(stories)
        self.assertEqual([s["source_url"] for s in out],
                         ["https://example.com/1", "https://example.com/4"])

    def test_tracking_params_canonicalised(self):
        self.assertEqual(
            ps.canonical_url("https://www.ft.com/content/abc?syn-25a6b1a6=1"),
            ps.canonical_url("https://www.ft.com/content/abc"))
        self.assertEqual(
            ps.canonical_url("https://www.marketwatch.com/story/x?mod=mw_rss_topstories"),
            "https://www.marketwatch.com/story/x")

    def test_sports_entertainment_guard(self):
        for headline, slug in [
            ("CJ Carr Helps Notre Dame Advance To CFP Semifinals", "sports"),
            ("AEW New Year's Smash Results As MJF Faces Takeshita", "sports"),
            ("MLB's Rob Manfred Responds To Congressional Letter", "sports"),
            ("Netflix's Best New Show Has Dual 100% Rotten Tomatoes Scores", "entertainment"),
            ("'Werwulf' Banned From Theaters In India", "entertainment"),
        ]:
            self.assertEqual(
                ps.recategorise("business-economy", headline, "https://example.com/x"),
                slug, headline)
        # Business angle still vetoes.
        self.assertEqual(
            ps.recategorise("business-economy", "Netflix shares jump after earnings beat",
                            "https://example.com/y"), "business-economy")
