import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from reel_patterns import (
    build_relevant_news,
    diversify_pattern_order,
    parse_pattern_output,
    score_relevant_link,
    validate_hook,
)


VALID_60 = " ".join(["word"] * 60)
VALID_PAYOFF_60 = "Borrowers could see a $1,066 jump in monthly mortgage payments when adjustable-rate loans reset. " + " ".join(["word"] * 46)


def validate_summary(value, _title):
    return value if isinstance(value, str) and len(value.split()) == 60 else ""


class ReelPatternTests(unittest.TestCase):
    def test_valid_structured_pattern_keeps_hook_and_source_fields(self):
        payload = {
            "pattern": "your_money",
            "hook_headline": "Your mortgage payment could jump by $1,066",
            "summary_60": VALID_PAYOFF_60,
            "what": "A fixed-rate mortgage resets to a higher payment.",
            "why": "The original fixed period is ending.",
            "gains": None,
            "loses": "Borrowers whose payments reset higher.",
            "what_next": "The lender will issue the revised payment schedule.",
            "source_sides_present": True,
        }
        summary, metadata = parse_pattern_output(payload, "Mortgage reset", validate_summary, source_text="Borrowers whose mortgage payments reset higher could see a $1,066 monthly jump when the fixed-rate period ends.")
        self.assertEqual(summary, VALID_PAYOFF_60)
        self.assertEqual(metadata["pattern"], "your_money")
        self.assertEqual(metadata["hook_headline"], payload["hook_headline"])
        self.assertIsNone(metadata["gains"])
        self.assertEqual(metadata["loses"], payload["loses"])
        self.assertFalse(metadata["source_sides_present"])

    def test_jargon_hook_degrades_to_original_headline_plain_update(self):
        payload = {
            "pattern": "what_next", "hook_headline": "MPC may change your loan rate",
            "summary_60": VALID_60, "source_sides_present": False,
        }
        _, metadata = parse_pattern_output(payload, "RBI decision", validate_summary)
        self.assertEqual(metadata["pattern"], "plain_update")
        self.assertEqual(metadata["hook_headline"], "")

    def test_plain_update_keeps_plain_headline_without_forcing_pattern(self):
        payload = {
            "pattern": "plain_update",
            "hook_headline": "Governments may have more room to spend as the economy grows",
            "summary_60": VALID_60,
            "source_sides_present": False,
        }
        _, metadata = parse_pattern_output(payload, "Nominal GDP", validate_summary)
        self.assertEqual(metadata["pattern"], "plain_update")
        self.assertEqual(metadata["hook_headline"], "")

    def test_unsupported_gain_or_loss_is_removed(self):
        payload = {
            "pattern": "gain_vs_lose",
            "hook_headline": "A policy change could affect borrowers",
            "summary_60": VALID_60,
            "gains": "Investors receive a new dividend",
            "loses": "Retail customers pay higher fees",
            "source_sides_present": True,
        }
        _, metadata = parse_pattern_output(
            payload, "Policy change", validate_summary,
            source_text="The regulator published a consultation paper about reporting dates.",
        )
        self.assertEqual(metadata["pattern"], "plain_update")
        self.assertIsNone(metadata["gains"])
        self.assertIsNone(metadata["loses"])
        self.assertFalse(metadata["source_sides_present"])

    def test_plain_update_is_not_forced_into_a_pattern(self):
        payload = {
            "pattern": "plain_update", "hook_headline": "",
            "summary_60": VALID_60, "gains": None, "loses": None,
            "source_sides_present": False,
        }
        _, metadata = parse_pattern_output(payload, "Demographic report", validate_summary)
        self.assertEqual(metadata["pattern"], "plain_update")
        self.assertFalse(metadata["source_sides_present"])

    def test_invalid_summary_and_generic_copy_are_rejected(self):
        self.assertIsNone(parse_pattern_output({"pattern":"number_shock","hook_headline":"A big number","summary_60":"too short"}, "Title", validate_summary))
        generic = " ".join(["investors", "will", "watch", "closely"] + ["word"] * 56)
        self.assertIsNone(parse_pattern_output({"pattern":"number_shock","hook_headline":"A real number changes the story","summary_60":generic}, "Title", validate_summary))

    def test_production_20_story_snapshot_measures_three_link_coverage(self):
        fixture_path = Path(__file__).parent / "fixtures" / "reel_production_20_story_direction_snapshot.json"
        snapshot = json.loads(fixture_path.read_text(encoding="utf-8"))
        stories = snapshot["stories"]
        self.assertEqual(len(stories), 20)
        link_counts = [
            len(item["upstream"]) + len(item["downstream"])
            for item in stories
        ]
        with_three = sum(count >= 3 for count in link_counts)
        coverage = with_three / len(stories) * 100
        self.assertEqual(sum(count > 0 for count in link_counts), 2)
        self.assertEqual(with_three, 0)
        self.assertEqual(coverage, 0.0)

    def test_gold_price_story_is_upstream_context_for_later_rbi_relief_story(self):
        relief_story = {
            "id": 23905,
            "headline": "RBI seeks relief for gold-loan NBFCs amid falling prices",
            "summary_60": "Falling gold prices are putting pressure on lenders and collateral values.",
            "content": "Lenders seek relaxation amid a gold price correction and rising collateral pressure.",
            "rss_category_slug": "markets-finance",
            "rss_subcategory_slug": "banking",
            "published_at": "2026-12-25 13:25:00",
        }
        price_story = {
            "id": 23891,
            "headline": "Gold price fall raises risks for lenders with gold-loan exposure",
            "summary_60": "Gold prices fell 25%, raising collateral risk for lenders.",
            "content": "Falling gold prices raise risks for gold-loan NBFCs and other lenders.",
            "rss_category_slug": "markets-finance",
            "rss_subcategory_slug": "banking",
            "published_at": "2026-12-25 12:33:00",
        }
        link = score_relevant_link(relief_story, price_story)
        self.assertEqual(link["direction"], "upstream")
        self.assertEqual(link["link_type"], "evidence_chain")
        self.assertGreaterEqual(link["score"], 0.62)
        reverse = score_relevant_link(price_story, relief_story)
        self.assertEqual(reverse["direction"], "downstream")
        self.assertEqual(reverse["link_type"], "evidence_chain")
        result, meta = build_relevant_news(relief_story, [price_story], include_meta=True)
        self.assertEqual([item["id"] for item in result["upstream"]], [23891])
        self.assertEqual(meta["returned_topic_links"], 1)
        self.assertEqual(meta["returned_causal_links"], 0)
        self.assertEqual(result["downstream"], [])

    def test_unrelated_story_is_not_linked(self):
        current = {
            "id": 1, "headline": "Gold loan lenders seek RBI relief amid price pressure",
            "summary_60": "Falling gold prices are raising collateral risks.",
            "content": "Lenders seek relief after gold prices fall.",
            "rss_category_slug": "markets-finance", "rss_subcategory_slug": "banking",
            "published_at": "2026-12-25 13:25:00",
        }
        unrelated = {
            "id": 2, "headline": "NFL referees keep day jobs despite high salaries",
            "summary_60": "Officials balance sports work and other careers.",
            "content": "The league discussed referee pay and schedules.",
            "rss_category_slug": "world-international", "rss_subcategory_slug": "sports",
            "published_at": "2026-12-26 10:00:00",
        }
        self.assertIsNone(score_relevant_link(current, unrelated))

    def test_same_subcategory_generic_finance_overlap_is_not_enough(self):
        gold_story = {
            "id": 20, "headline": "RBI sounds out gold-loan NBFCs on relief amid price correction",
            "summary_60": "Gold loan NBFCs seek regulatory relief as falling gold prices raise asset risks.",
            "content": "Gold loan NBFCs have sought relaxation in NPA norms and loan tenures.",
            "rss_category_slug": "business-economy", "rss_subcategory_slug": "rbi-banking",
            "published_at": "2026-12-25 13:25:00",
        }
        bnpl_story = {
            "id": 21, "headline": "BNPL loans for groceries could make prices rise",
            "summary_60": "Consumers use buy now pay later for groceries, and retailers may raise prices.",
            "content": "A study says merchant fees from BNPL purchases may be reflected in grocery prices.",
            "rss_category_slug": "business-economy", "rss_subcategory_slug": "rbi-banking",
            "published_at": "2026-12-25 12:00:00",
        }
        self.assertIsNone(score_relevant_link(gold_story, bnpl_story))

    def test_same_category_without_same_sector_or_named_entity_is_not_enough(self):
        current = {
            "id": 10, "headline": "Gold prices pressure gold-loan lenders",
            "summary_60": "Gold prices fell and raised collateral risk for lenders.",
            "content": "Gold loan companies face asset quality pressure.",
            "rss_category_slug": "business-economy", "rss_subcategory_slug": "rbi-banking",
            "published_at": "2026-12-25 12:00:00",
        }
        candidate = {
            "id": 11, "headline": "Indian IT firms review hiring after policy changes",
            "summary_60": "Companies are reviewing hiring plans amid uncertainty.",
            "content": "The sector faces business uncertainty and possible job changes.",
            "rss_category_slug": "business-economy", "rss_subcategory_slug": "technology",
            "published_at": "2026-12-26 12:00:00",
        }
        self.assertIsNone(score_relevant_link(current, candidate))


    def test_fenced_json_model_response_is_parsed_as_structured_output(self):
        payload = {
            "pattern": "your_money",
            "hook_headline": "Your mortgage payment could jump by $1,066",
            "summary_60": VALID_PAYOFF_60,
            "source_sides_present": False,
        }
        raw = "```json\n" + __import__("json").dumps(payload) + "\n```"
        summary, metadata = parse_pattern_output(
            raw, "Adjustable-rate mortgages return", validate_summary,
            source_text="Borrowers could see a $1,066 jump in monthly mortgage payments.",
        )
        self.assertEqual(summary, VALID_PAYOFF_60)
        self.assertEqual(metadata["pattern"], "your_money")
        self.assertEqual(metadata["hook_headline"], payload["hook_headline"])

    def test_hook_must_be_grounded_in_its_own_summary(self):
        payload = {
            "pattern": "number_shock",
            "hook_headline": "Your grocery bill could rise as stores pass BNPL fees along",
            "summary_60": VALID_60,
            "source_sides_present": False,
        }
        summary, metadata = parse_pattern_output(
            payload, "MacKenzie Scott gives $1 billion to food banks", validate_summary,
            source_text="MacKenzie Scott donated $1 billion to food banks.",
        )
        self.assertEqual(summary, VALID_60)
        self.assertEqual(metadata["pattern"], "plain_update")
        self.assertEqual(metadata["hook_headline"], "")

    def test_hook_validator_has_no_personal_cue_requirement(self):
        ok, reason = validate_hook(
            "Why did your job history change on the EPFO portal?",
            "EPFO members flag job record anomalies",
            "EPFO members reported changed job history after a central database migration.",
        )
        self.assertTrue(ok)
        self.assertEqual(reason, "accepted")

        ok, reason = validate_hook(
            "Homeowners could face a $1,066 monthly payment hike in 2027",
            "Adjustable-rate mortgages return",
            "Homeowners could see a $1,066 monthly payment increase in 2027.",
        )
        self.assertTrue(ok)
        self.assertEqual(reason, "accepted")

        ok, reason = validate_hook(
            "Trump orders review of US firms shifting jobs overseas, targeting India's booming GCC sector",
            "Can Donald Trump’s offshoring review impact India’s IT jobs and GCC boom?",
            "Donald Trump ordered a review of companies shifting white-collar jobs overseas. India's global capability centre industry is in focus.",
        )
        self.assertTrue(ok)
        self.assertEqual(reason, "accepted")

    def test_hook_validator_reports_exact_rejection_reason(self):
        cases = [
            ("MPC changes your loan rate for borrowers", "RBI loan rates", "MPC changes loan rates.", "jargon:MPC"),
            ("Banks borrow ₹88,229 crore this month", "Banks borrow funds", "Banks borrowed ₹22,000 crore.", "unsupported_number:88229"),
            ("Housing sales fall 8% across nine cities", "Housing sales fall 8% across 9 cities", "Housing sales fell 8% across nine cities.", "headline_copy"),
        ]
        for hook, title, source, expected in cases:
            with self.subTest(hook=hook):
                ok, reason = validate_hook(hook, title, source)
                self.assertFalse(ok)
                self.assertEqual(reason, expected)

    def test_factual_guard_rejects_additions_misrepresented_as_total_homeownership(self):
        from reel_patterns import validate_factual_claims
        ok, reason = validate_factual_claims(
            "Millennials now own more homes than Gen X.",
            "Millennials added 921,666 homeowners, while Gen X added 214,458 homeowners in the period.",
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "comparison_scope_mismatch:additions_not_totals")

    def test_factual_guard_rejects_asserted_bnpl_effect_when_source_is_conditional(self):
        from reel_patterns import validate_factual_claims
        ok, reason = validate_factual_claims(
            "BNPL grocery purchases are driving higher prices.",
            "Economists say BNPL grocery purchases could lead to higher prices.",
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "causal_claim_exceeds_source_modality")

    def test_hook_validator_normalizes_possessive_place_names(self):
        from reel_patterns import validate_hook
        ok, reason = validate_hook(
            "West Bengal's ₹1,610 crore farm aid splits payments by land size",
            "West Bengal launches Atal Krishak scheme with ₹1,610 crore farmer aid",
            "West Bengal announced ₹1,610 crore in transfers. Larger landholders receive ₹6,000 and smaller holders ₹4,000.",
        )
        self.assertTrue(ok, reason)
        self.assertEqual(reason, "accepted")

    def test_plain_language_hooks_avoid_finance_acronyms(self):
        from reel_patterns import validate_hook
        ok, reason = validate_hook(
            "Gold-loan lenders ask RBI for easier rules as prices fall",
            "RBI sounds out gold-loan NBFCs on regulatory relief",
            "The RBI sought views from gold-loan lenders as falling prices raise pressure.",
        )
        self.assertTrue(ok, reason)
        self.assertEqual(reason, "accepted")

    def test_factual_guard_rejects_bank_deposit_number_error(self):
        from reel_patterns import validate_factual_claims
        ok, reason = validate_factual_claims(
            "Deposits contracted by ₹2 crore during the fortnight.",
            "Deposits contracted by ₹2.86 trillion during the fortnight.",
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "contradicted_number:deposits:2!=2.86")

    def test_factual_guard_rejects_additions_misreported_as_total_homeownership(self):
        from reel_patterns import validate_factual_claims
        source = (
            "Millennials added 921,666 homeowners, compared with 214,458 for Gen X. "
            "The comparison tracks additions, not total homeowners."
        )
        ok, reason = validate_factual_claims(
            "Millennials surpassed Gen X in total homeownership, 921,666 to 214,458.",
            source,
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "comparison_scope_mismatch:additions_not_totals")

    def test_factual_guard_rejects_assertive_forecast_from_conditional_source(self):
        from reel_patterns import validate_factual_claims
        ok, reason = validate_factual_claims(
            "RBI staff predict higher-than-budgeted nominal GDP growth.",
            "The possibility of higher-than-budgeted nominal GDP growth could bolster tax collections.",
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "assertive_forecast_exceeds_source_modality")

    def test_factual_guard_accepts_source_stated_mean_relationship(self):
        from reel_patterns import validate_factual_claims
        ok, reason = validate_factual_claims(
            "A smaller workforce may cause the unemployment rate to understate job market weakness.",
            "A smaller workforce means the unemployment rate is likely understating weakness.",
        )
        self.assertTrue(ok, reason)

    def test_factual_guard_accepts_source_stated_arising_from_relationship(self):
        from reel_patterns import validate_factual_claims
        ok, reason = validate_factual_claims(
            "Gold-loan lenders sought relief due to pressure arising from falling gold prices.",
            "Gold-loan lenders sought relief amid stress arising from a sharp correction in gold prices.",
        )
        self.assertTrue(ok, reason)

    def test_factual_guard_accepts_source_stated_drive_relationship(self):
        from reel_patterns import validate_factual_claims
        sentence = "Tight liquidity and rising funding costs drive lenders to seek long-term resources."
        ok, reason = validate_factual_claims(sentence, sentence)
        self.assertTrue(ok, reason)

    def test_factual_guard_rejects_bnpl_causal_upgrade(self):
        from reel_patterns import validate_factual_claims
        ok, reason = validate_factual_claims(
            "BNPL use directly leads to higher grocery prices for everyone.",
            "Economists say this payment choice could make grocery prices rise for everyone.",
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "causal_claim_exceeds_source_modality")

    def test_factual_guard_rejects_unsupported_record_borrowing_claim(self):
        from reel_patterns import validate_factual_claims
        ok, reason = validate_factual_claims(
            "Banks raised record funds through infrastructure bonds.",
            "Banks raised ₹22,000 crore through infrastructure bonds after an eight-month pause.",
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "unsupported_comparison:record_not_in_source")


    def test_hook_validator_rejects_a_copy_of_the_original_headline(self):
        ok, reason = validate_hook(
            "Housing sales fall 8% to 103,000 units across nine cities",
            "Housing sales fall 8% to 103,000 units across nine cities",
            "Housing sales fell 8% to 103,000 units across nine cities.",
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "headline_copy")

    def test_topic_link_uses_time_direction_without_causal_claim(self):
        earlier = {
            "id": 30, "headline": "Housing sales slow as new supply falls",
            "summary_60": "Home sales in major cities fell as developers delayed housing launches.",
            "content": "Residential housing inventory and launches declined across several cities.",
            "rss_category_slug": "business-economy", "rss_subcategory_slug": "real-estate",
            "published_at": "2026-12-20 10:00:00",
        }
        later = {
            "id": 31, "headline": "Millennials add more homeowners than Gen X",
            "summary_60": "Homeownership additions rose among millennials in the latest housing sales data.",
            "content": "Housing sales and ownership data compares millennial and Gen X buyers.",
            "rss_category_slug": "business-economy", "rss_subcategory_slug": "real-estate",
            "published_at": "2026-12-22 10:00:00",
        }
        link = score_relevant_link(later, earlier)
        self.assertIsNotNone(link)
        self.assertEqual(link["link_type"], "topic")
        self.assertEqual(link["direction"], "upstream")
        self.assertTrue(link["evidence_terms"])
        self.assertIn("not a cause claim", link["curiosity_reason"])

    def test_topic_link_uses_time_direction_without_causal_claim(self):
        earlier = {
            "id": 30, "headline": "Housing sales slow as new supply falls",
            "summary_60": "Home sales in major cities fell as developers delayed housing launches.",
            "content": "Residential housing inventory and launches declined across several cities.",
            "rss_category_slug": "business-economy", "rss_subcategory_slug": "real-estate",
            "published_at": "2026-12-20 10:00:00",
        }
        later = {
            "id": 31, "headline": "Millennials add more homeowners than Gen X",
            "summary_60": "Homeownership additions rose among millennials in the latest housing sales data.",
            "content": "Housing sales and ownership data compares millennial and Gen X buyers.",
            "rss_category_slug": "business-economy", "rss_subcategory_slug": "real-estate",
            "published_at": "2026-12-22 10:00:00",
        }
        link = score_relevant_link(later, earlier)
        self.assertIsNotNone(link)
        self.assertEqual(link["link_type"], "topic")
        self.assertEqual(link["direction"], "upstream")
        self.assertTrue(link["evidence_terms"])
        self.assertIn("not a cause claim", link["curiosity_reason"])
        result, meta = build_relevant_news(later, [earlier], include_meta=True)
        self.assertEqual(meta["candidate_count"], 1)
        self.assertEqual(meta["returned_topic_links"], 1)


    def test_causal_link_requires_explicit_causal_language(self):
        earlier = {
            "id": 40, "headline": "Central bank raises capital requirement for lenders",
            "summary_60": "Banks must hold more capital for unsecured loans.",
            "content": "The requirement raises funding costs because lenders need additional reserves.",
            "rss_category_slug": "markets-finance", "rss_subcategory_slug": "banking",
            "published_at": "2026-12-20 10:00:00",
        }
        later = {
            "id": 41, "headline": "Loan rates rise after capital requirement change",
            "summary_60": "Lenders raised loan rates because the new capital rules increased funding costs.",
            "content": "Banks said the new capital requirement led to higher lending costs.",
            "rss_category_slug": "markets-finance", "rss_subcategory_slug": "banking",
            "published_at": "2026-12-22 10:00:00",
        }
        link = score_relevant_link(later, earlier)
        self.assertIsNotNone(link)
        self.assertEqual(link["link_type"], "causal")
        self.assertEqual(link["direction"], "upstream")

    def test_pattern_mixing_keeps_category_priority_blocks(self):
        rows = [
            {"id":1,"rss_category_slug":"business-economy","pattern":"your_money"},
            {"id":2,"rss_category_slug":"business-economy","pattern":"your_money"},
            {"id":3,"rss_category_slug":"business-economy","pattern":"your_money"},
            {"id":4,"rss_category_slug":"business-economy","pattern":"number_shock"},
            {"id":5,"rss_category_slug":"markets-finance","pattern":"number_shock"},
            {"id":6,"rss_category_slug":"markets-finance","pattern":"what_next"},
        ]
        mixed = diversify_pattern_order(rows)
        self.assertEqual([r["rss_category_slug"] for r in mixed],
                         [r["rss_category_slug"] for r in rows])
        patterns = [r["pattern"] for r in mixed[:4]]
        self.assertNotEqual(patterns[:3], ["your_money"] * 3)


if __name__ == "__main__":
    unittest.main()
