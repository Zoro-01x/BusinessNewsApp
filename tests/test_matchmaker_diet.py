"""Batch 2 Matchmaker token diet: pre-filter 50 -> 12, teaser payloads, trimmed notes."""

import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from matchmaker import (  # noqa: E402
    CANDIDATE_TEASER_CHARS,
    PROMPT_CANDIDATE_LIMIT,
    _index_note_payload,
    _prefilter_candidates,
    _teaser_text,
    ensure_matchmaker_schema,
    match_story,
)


def valid_summary(seed):
    words = ("markets trade policy banks growth policy markets trade banks growth " * 6).split()
    return " ".join(words[:55]) + f" {seed}."


class TeaserTextTests(unittest.TestCase):
    def test_short_summary_passes_through(self):
        self.assertEqual(_teaser_text("Shares rose today. More follows."), "Shares rose today.")

    def test_empty_stays_empty(self):
        self.assertEqual(_teaser_text(""), "")
        self.assertEqual(_teaser_text(None), "")

    def test_decimal_point_is_not_a_sentence_end(self):
        self.assertEqual(
            _teaser_text("She pleaded guilty to a $5.48 crore fraud scheme today. More detail follows."),
            "She pleaded guilty to a $5.48 crore fraud scheme today.",
        )

    def test_long_sentence_cut_at_word_boundary(self):
        sentence = " ".join(["word"] * 80) + "."
        teaser = _teaser_text(sentence, 60)
        self.assertLessEqual(len(teaser), 62)
        self.assertTrue(teaser.endswith("…"))
        self.assertNotIn("  ", teaser)


class IndexNoteTrimTests(unittest.TestCase):
    def test_lists_and_fields_trimmed(self):
        note = {
            "force_changed": "x" * 300,
            "directly_affected": json.dumps(["a" * 120, "b", "c", "d", "e"]),
            "unstated_affected": json.dumps(["u1", "u2", "u3", "u4"]),
            "founder_decision_touched": "y" * 300,
            "hedge_level": "stated",
            "note_date": "2026-12-31",
        }
        payload = _index_note_payload(note)
        self.assertLessEqual(len(payload["force_changed"]), 140)
        self.assertLessEqual(len(payload["founder_decision_touched"]), 120)
        self.assertEqual(len(payload["directly_affected"]), 3)
        self.assertEqual(len(payload["unstated_affected"]), 3)
        self.assertTrue(all(len(item) <= 90 for item in payload["directly_affected"]))


def entry(story_id, headline, summary, slug="business-economy", note_date="2026-12-30"):
    return {
        "story_id": story_id,
        "row": {
            "id": story_id,
            "headline": headline,
            "summary_60": summary,
            "rss_category_slug": slug,
            "note_date": note_date,
        },
    }


class PrefilterCandidatesTests(unittest.TestCase):
    def setUp(self):
        self.story = {
            "headline": "Central bank raises benchmark rate",
            "summary_60": "The central bank raised the benchmark rate by 25 basis points for borrowers.",
            "rss_category_slug": "markets-finance",
            "published_at": "2026-12-31",
        }

    def test_keeps_only_strongest_twelve(self):
        entries = [entry(900, "Central bank rate benchmark decision", "central bank benchmark rate borrowers lenders")]
        for i in range(19):
            entries.append(entry(100 + i, f"Unrelated weather sports story number {i}", "rain falls over distant stadium crowd"))
        selected = _prefilter_candidates(self.story, entries)
        self.assertEqual(len(selected), PROMPT_CANDIDATE_LIMIT)
        self.assertIn(900, [item["story_id"] for item in selected])

    def test_small_pools_pass_through_unchanged(self):
        entries = [entry(1, "Alpha", "alpha"), entry(2, "Beta", "beta")]
        self.assertEqual(_prefilter_candidates(self.story, entries), entries)

    def test_deterministic(self):
        entries = [entry(i, f"Topic {i}", f"summary token{i}") for i in range(30)]
        first = [item["story_id"] for item in _prefilter_candidates(self.story, entries)]
        second = [item["story_id"] for item in _prefilter_candidates(self.story, entries)]
        self.assertEqual(first, second)


class PayloadDietIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """CREATE TABLE stories (
                id INTEGER PRIMARY KEY, headline TEXT, summary_60 TEXT,
                published_at TEXT, moderation_status TEXT,
                rss_category_slug TEXT DEFAULT 'business-economy'
            )"""
        )
        ensure_matchmaker_schema(self.conn)
        for cid in range(10, 25):
            self.conn.execute(
                "INSERT INTO stories (id, headline, summary_60, published_at, moderation_status) VALUES (?, ?, ?, ?, 'approved')",
                (
                    cid,
                    f"Borrowing costs reshape manufacturer plans {cid}",
                    valid_summary(cid) + " " + ("extra delayed equipment purchases financing lenders squeeze demand " * 4),
                    "2026-12-30",
                ),
            )
            self.conn.execute(
                """INSERT INTO story_index_notes
                   (story_id, status, force_changed, directly_affected, unstated_affected,
                    founder_decision_touched, hedge_level, note_date)
                   VALUES (?, 'complete', ?, ?, ?, ?, ?, ?)""",
                (
                    cid,
                    "Financing costs changed",
                    json.dumps(["small firms", "equipment buyers", "suppliers", "lenders", "retailers"]),
                    json.dumps(["vendors"]),
                    "Whether to delay spending",
                    "stated",
                    "2026-12-30",
                ),
            )
        self.conn.execute(
            "INSERT INTO stories (id, headline, summary_60, published_at, moderation_status) VALUES (99, ?, ?, '2026-12-31', 'approved')",
            (
                "Central bank raises benchmark rate again",
                valid_summary("target"),
            ),
        )
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_payload_sends_at_most_twelve_teaser_candidates(self):
        captured = {}

        def fake_model(prompt):
            captured["payload"] = json.loads(prompt)
            return json.dumps({
                "index_note": {
                    "force_changed": "Rates changed",
                    "directly_affected": ["borrowers"],
                    "unstated_affected": ["suppliers"],
                    "founder_decision_touched": "Whether to borrow",
                    "hedge_level": "stated",
                },
                "connections": [],
            })

        result = match_story(self.conn, 99, model_call=fake_model)
        self.assertEqual(result["status"], "complete")
        site_index = captured["payload"]["site_index"]
        self.assertEqual(len(site_index), PROMPT_CANDIDATE_LIMIT)
        for candidate in site_index:
            self.assertLessEqual(len(candidate["summary"]), CANDIDATE_TEASER_CHARS + 1)
            self.assertLessEqual(len(candidate["index_note"]["directly_affected"]), 3)


if __name__ == "__main__":
    unittest.main()
