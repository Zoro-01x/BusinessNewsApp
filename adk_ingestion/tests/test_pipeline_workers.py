"""Workers 2-4 + pipeline checks — no network, fake feeds/summarizer only.

Run from BusinessNewsApp/:  python adk_ingestion/tests/test_pipeline_workers.py
"""

import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from adk_ingestion.classify_worker import classify_record  # noqa: E402
from adk_ingestion.finish_worker import (  # noqa: E402
    extract_entities,
    finish_record,
    score_related_detailed,
)
from adk_ingestion.pipeline import run_pipeline  # noqa: E402
from adk_ingestion.quality_worker import check_record, gate_records  # noqa: E402


def base_record(**kw):
    rec = {
        "guid": "g1",
        "dedupe_key": "key1",
        "link": "https://example.com/story",
        "source_url": "https://example.com/story",
        "source_name": "Reuters",
        "title": "RBI cuts repo rate by 25 basis points",
        "body_text": "Reserve Bank of India cut repo rate as inflation cooled. Markets rallied.",
        "description": "Reserve Bank of India cut repo rate as inflation cooled.",
        "published_at": "2026-12-15 09:30:00",
        "author": "",
        "image_url": "",
        "image_source": "none",
        "image_fetched_at": "",
        "category_slug": "business-economy",
        "keywords": ["repo-rate"],
        "entities": ["rbi"],
        "country": "india",
    }
    rec.update(kw)
    return rec


class TestClassify(unittest.TestCase):
    def test_real_taxonomy_rbi_headline(self):
        rec = classify_record(base_record())
        self.assertEqual(rec["category_slug"], "business-economy")
        self.assertEqual(rec["subcategory_slug"], "rbi-banking")
        self.assertIsInstance(rec["keywords"], list)

    def test_injected_classifier_mapping_passed_through(self):
        def fake(title, desc):
            return {"category": "Cat", "subcategory": "Sub", "category_slug": "cat", "subcategory_slug": "sub", "score": 9}

        rec = classify_record(base_record(), classify_fn=fake)
        self.assertEqual(rec["category_slug"], "cat")
        self.assertEqual(rec["classify_score"], 9)


class TestQuality(unittest.TestCase):
    def test_good_record_passes(self):
        verdict = check_record(base_record(), trusted_names={"Reuters"})
        self.assertTrue(verdict["passed"], verdict)

    def test_invalid_date_rejected(self):
        verdict = check_record(base_record(published_at="15/12/2026"), trusted_names={"Reuters"})
        self.assertIn("invalid_date", verdict["reasons"])
        self.assertFalse(verdict["passed"])

    def test_untrusted_source_rejected(self):
        verdict = check_record(base_record(source_name="SpamBlog"), trusted_names={"Reuters"})
        self.assertIn("untrusted_source", verdict["reasons"])

    def test_duplicate_and_near_duplicate_rejected(self):
        existing = [base_record()]
        passed, rejected = gate_records(
            [base_record(guid="other")], trusted_names={"Reuters"}, existing_records=existing
        )
        # same dedupe_key as existing -> duplicate_key; same title -> near duplicate
        self.assertEqual(passed, [])
        self.assertIn("duplicate_key", rejected[0]["reasons"])
        self.assertIn("near_duplicate_title", rejected[0]["reasons"])

    def test_deal_story_rejected(self):
        rec = base_record(title="Coupon code: get 50% off promo code today", body_text="Use this coupon code now")
        verdict = check_record(rec, trusted_names={"Reuters"})
        self.assertIn("deal_story", verdict["reasons"])

    def test_not_business_relevant_rejected(self):
        rec = base_record(
            title="Celebrity gossip movie awards night highlights",
            body_text="Bollywood stars walked the red carpet at the awards night.",
            description="Bollywood stars walked the red carpet.",
            category_slug="entertainment",
            keywords=[],
            entities=[],
        )
        verdict = check_record(rec, trusted_names={"Reuters"})
        self.assertIn("not_business_relevant", verdict["reasons"])


class TestFinishAndRelated(unittest.TestCase):
    def test_extract_entities(self):
        found = extract_entities("RBI meets Reliance and Adani leaders", ["RBI", "Reliance", "Adani", "TCS"])
        self.assertEqual(found, ["adani", "rbi", "reliance"])

    def test_category_only_never_reaches_40(self):
        cand = base_record(keywords=[], entities=[], country="")
        other = base_record(guid="g2", dedupe_key="key2", keywords=[], entities=[], country="")
        score, breakdown = score_related_detailed(cand, other)
        self.assertEqual(score, 20)  # category 10 + recency(<=7d) 10
        self.assertLess(score, 40)

    def test_entity_plus_keyword_passes(self):
        other = base_record(guid="g2", dedupe_key="key2")
        score, breakdown = score_related_detailed(base_record(), other)
        self.assertGreaterEqual(score, 80)
        self.assertEqual(breakdown["entity"], 50)
        self.assertEqual(breakdown["keyword"], 30)

    def test_keyword_plus_recency_exactly_40_and_thread(self):
        other = base_record(guid="g2", dedupe_key="key2", entities=[], category_slug="markets-finance", country="us")
        score, breakdown = score_related_detailed(base_record(), other)
        self.assertEqual(breakdown["keyword"] + breakdown["recency"], 40)

    def test_cause_effect_pair(self):
        cand = base_record(keywords=["crude-oil"], entities=[], category_slug="business-economy")
        other = base_record(guid="g2", dedupe_key="key2", keywords=["transport-cost"], entities=[], category_slug="business-economy")
        _, breakdown = score_related_detailed(cand, other)
        self.assertEqual(breakdown["cause_effect"], 25)

    def test_finish_summary_word_cap_and_related(self):
        def fake_summarizer(title, body, source):
            return " ".join(["word"] * 70)

        existing = base_record(guid="old", dedupe_key="oldkey")
        finished = finish_record(base_record(), corpus=[existing], summarizer=fake_summarizer)
        self.assertEqual(len(finished["summary_60"].split()), 60)
        self.assertEqual(finished["entities"], ["rbi"])
        self.assertGreaterEqual(len(finished["related_links"]), 1)
        self.assertGreaterEqual(finished["related_links"][0]["score"], 40)
        self.assertNotEqual(finished["related_links"][0]["dedupe_key"], "key1")


def _feed(entries):
    return SimpleNamespace(entries=entries)


def _entry(title, link, guid, summary, published=(2026, 12, 15, 9, 30, 0, 0, 0, 0)):
    return {"title": title, "link": link, "id": guid, "summary": summary, "published_parsed": published}


class TestPipeline(unittest.TestCase):
    def test_end_to_end_counts(self):
        existing = {
            "dedupe_key": "existingkey",
            "title": "RBI holds repo rate steady",
            "published_at": "2026-12-14 09:00:00",
            "category_slug": "business-economy",
            "keywords": ["repo-rate"],
            "entities": ["rbi"],
            "country": "india",
            "summary_60": "Existing summary.",
            "thread_key": "rbi|repo-rate",
        }
        feeds = {
            "good": _feed([
                _entry("RBI cuts repo rate by 25 basis points", "https://example.com/rbi-cut", "n1",
                       "Reserve Bank of India cut repo rate as inflation cooled and markets rallied."),
                _entry("Duplicate of existing", "https://example.com/rbi-cut", "n1dup",
                       "Reserve Bank of India cut repo rate as inflation cooled."),
            ]),
            "junk": _feed([
                _entry("Celebrity gossip movie awards night highlights", "https://example.com/gossip", "n2",
                       "Bollywood stars walked the red carpet at the awards night."),
            ]),
        }

        def fetch_fn(url):
            if url == "dead":
                raise RuntimeError("down")
            return feeds[url]

        def fake_summarizer(title, body, source):
            return " ".join(["summary"] * 70)

        sources = [
            {"rss_url": "good", "name": "Reuters", "id": 1},
            {"rss_url": "junk", "name": "Reuters", "id": 1},
            {"rss_url": "dead", "name": "Reuters", "id": 1},
        ]
        result = run_pipeline(
            sources,
            existing_records=[existing],
            fetch_fn=fetch_fn,
            summarizer=fake_summarizer,
            entity_list=["RBI"],
            sleep_fn=lambda s: None,
        )
        counts = result["counts"]
        self.assertEqual(counts["fetched_new"], 2)  # good story + gossip (dup entry dropped in fetch)
        self.assertEqual(counts["duplicates"], 1)
        self.assertEqual(counts["finished"], 1)
        self.assertEqual(counts["rejected_quality"], 1)
        finished = result["records"][0]
        self.assertRegex(finished["published_at"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
        self.assertEqual(len(finished["summary_60"].split()), 60)
        self.assertGreaterEqual(finished["related_links"][0]["score"], 40)
        self.assertEqual(finished["related_links"][0]["dedupe_key"], "existingkey")
        reasons = result["rejected"][0]["reasons"]
        self.assertTrue("not_business_relevant" in reasons or "deal_story" in reasons, reasons)


if __name__ == "__main__":
    unittest.main(verbosity=2)
