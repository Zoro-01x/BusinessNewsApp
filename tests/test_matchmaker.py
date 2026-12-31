"""Deterministic tests for Wordds Matchmaker evidence and persistence gates."""
import json
import os
import sqlite3
from contextlib import contextmanager
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from matchmaker import MatchmakerQuotaExhausted, _cloudflare_generate, backfill_matchmaker, ensure_matchmaker_schema, match_story


class MatchmakerTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """CREATE TABLE stories (
                id INTEGER PRIMARY KEY,
                headline TEXT,
                summary_60 TEXT,
                published_at TEXT,
                moderation_status TEXT,
                rss_category_slug TEXT DEFAULT 'business-economy'
            )"""
        )
        ensure_matchmaker_schema(self.conn)
        self.conn.execute(
            "INSERT INTO stories (id, headline, summary_60, published_at, moderation_status) VALUES (1, ?, ?, ?, ?)",
            (
                "Central bank raises benchmark rate",
                "The central bank raised the benchmark rate by 25 basis points, increasing borrowing costs for small firms.",
                "2026-12-29",
                "approved",
            ),
        )
        self.conn.execute(
            """INSERT INTO story_index_notes
               (story_id, status, force_changed, directly_affected, unstated_affected,
                founder_decision_touched, hedge_level, note_date)
               VALUES (1, 'complete', ?, ?, ?, ?, ?, ?)""",
            (
                "Banks increase borrowing costs for small manufacturers",
                json.dumps(["small firms"]),
                json.dumps(["equipment buyers"]),
                "Whether to delay capital spending",
                "stated",
                "2026-12-29",
            ),
        )
        self.conn.execute(
            "INSERT INTO stories (id, headline, summary_60, published_at, moderation_status) VALUES (2, ?, ?, ?, ?)",
            (
                "Manufacturers delay equipment purchases as supplier costs rise",
                "Small manufacturers report delayed equipment purchases as financing costs rise after lenders tighten credit. Industry groups said the squeeze is forcing firms to postpone hiring, renegotiate supplier terms and draw down cash reserves while they wait for borrowing costs to stabilize over coming quarters ahead amid weak demand.",
                "2026-12-30",
                "pending",
            ),
        )
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def _response(self, hook):
        return json.dumps({
            "index_note": {
                "force_changed": "Financing costs are affecting equipment decisions",
                "directly_affected": ["small manufacturers"],
                "unstated_affected": ["equipment suppliers"],
                "founder_decision_touched": "Whether to delay capital spending or renegotiate financing",
                "hedge_level": "possible",
            },
            "connections": [{
                "to_story_id": 1,
                "why_it_matters_hook": hook,
                "shared_force": "Higher borrowing costs",
                "relationship_type": "possible",
                "evidence_from_story": "manufacturers report delayed equipment purchases as financing costs rise",
                "evidence_to_story": "increasing borrowing costs for small firms",
                "founder_decision_touched": "Whether to delay capital spending or renegotiate financing",
                "hedge_level": "possible",
            }],
        })

    def test_persists_index_and_evidence_backed_connection_then_publishes(self):
        result = match_story(
            self.conn,
            2,
            publish_after_matchmaker=True,
            model_call=lambda _prompt: self._response(
                "Higher borrowing costs may push manufacturers to delay equipment upgrades."
            ),
        )
        self.assertEqual(result, {"status": "complete", "connections": 1})
        note = self.conn.execute(
            "SELECT status, force_changed, publish_after_matchmaker FROM story_index_notes WHERE story_id = 2"
        ).fetchone()
        self.assertEqual(note["status"], "complete")
        self.assertTrue(note["force_changed"])
        self.assertEqual(note["publish_after_matchmaker"], 0)
        story = self.conn.execute(
            "SELECT moderation_status FROM stories WHERE id = 2"
        ).fetchone()
        self.assertEqual(story["moderation_status"], "approved")
        connection = self.conn.execute(
            "SELECT relationship_type, evidence_from_story, evidence_to_story FROM story_connections"
        ).fetchone()
        self.assertEqual(connection["relationship_type"], "possible")
        self.assertTrue(connection["evidence_from_story"])
        self.assertTrue(connection["evidence_to_story"])

    def test_publish_blocked_when_summary_fails_gate(self):
        self.conn.execute(
            "INSERT INTO stories (id, headline, summary_60, published_at, moderation_status) VALUES (3, ?, ?, ?, 'pending')",
            (
                "Central bank raises benchmark rate again",
                "The central bank raised rates by 25 basis points today.",
                "2026-12-30",
            ),
        )
        self.conn.commit()
        result = match_story(
            self.conn, 3, publish_after_matchmaker=True,
            model_call=lambda _prompt: self._response("hook"),
        )
        self.assertEqual(result["status"], "summary_gate_failed")
        story = self.conn.execute(
            "SELECT moderation_status FROM stories WHERE id = 3"
        ).fetchone()
        self.assertEqual(story["moderation_status"], "pending")

    def test_rejects_absolute_will_claim(self):
        result = match_story(
            self.conn,
            2,
            model_call=lambda _prompt: self._response(
                "Higher borrowing costs will force manufacturers to delay equipment upgrades."
            ),
        )
        self.assertEqual(result["connections"], 0)
        count = self.conn.execute("SELECT COUNT(*) FROM story_connections").fetchone()[0]
        self.assertEqual(count, 0)

    def test_rejects_evidence_not_present_in_both_stories(self):
        payload = json.loads(self._response(
            "Higher borrowing costs may push manufacturers to delay equipment upgrades."
        ))
        payload["connections"][0]["evidence_to_story"] = "The central bank promised a rate cut next month."
        result = match_story(
            self.conn,
            2,
            model_call=lambda _prompt: json.dumps(payload),
        )
        self.assertEqual(result["connections"], 0)
        count = self.conn.execute("SELECT COUNT(*) FROM story_connections").fetchone()[0]
        self.assertEqual(count, 0)

    def test_empty_connections_still_persists_index_note(self):
        payload = json.loads(self._response(
            "Higher borrowing costs may push manufacturers to delay equipment upgrades."
        ))
        payload["connections"] = []
        result = match_story(
            self.conn,
            2,
            model_call=lambda _prompt: json.dumps(payload),
        )
        self.assertEqual(result, {"status": "complete", "connections": 0})
        status = self.conn.execute(
            "SELECT status FROM story_index_notes WHERE story_id = 2"
        ).fetchone()[0]
        self.assertEqual(status, "complete")

    def _seed_event_candidates(self):
        rows = [
            (3, "Hacker steals Gemini AI code from cloud testing environment",
             "A hacker breached a cloud testing environment and stole copies of Google Gemini AI model code, alarming security experts about model theft risks."),
            (4, "Google confirms Gemini model code stolen in cyberattack on testing systems",
             "Google confirmed attackers stole Gemini model code during a cyberattack on cloud testing systems, raising security concerns among AI researchers."),
            (5, "Airlines cut fares as jet fuel prices fall",
             "Airlines announced fare reductions as jet fuel prices declined for a third consecutive month, intensifying competition on domestic routes."),
        ]
        for sid, headline, summary in rows:
            self.conn.execute(
                "INSERT INTO stories (id, headline, summary_60, published_at, moderation_status) VALUES (?, ?, ?, ?, 'approved')",
                (sid, headline, summary, "2026-12-30"),
            )
            self.conn.execute(
                """INSERT INTO story_index_notes
                   (story_id, status, force_changed, directly_affected, unstated_affected,
                    founder_decision_touched, hedge_level, note_date)
                   VALUES (?, 'complete', ?, ?, ?, ?, ?, ?)""",
                (
                    sid,
                    "Indexed event force",
                    json.dumps(["operators"]),
                    json.dumps(["suppliers"]),
                    "Whether to adjust spending",
                    "possible",
                    "2026-12-30",
                ),
            )
        self.conn.commit()

    def _conn_item(self, to_id, hook, evidence_to):
        return {
            "to_story_id": to_id,
            "why_it_matters_hook": hook,
            "shared_force": "Shared pressure",
            "relationship_type": "possible",
            "evidence_from_story": "manufacturers report delayed equipment purchases as financing costs rise",
            "evidence_to_story": evidence_to,
            "founder_decision_touched": "Whether to delay spending or renegotiate",
            "hedge_level": "possible",
        }

    def _multi_response(self, connections):
        return json.dumps({
            "index_note": {
                "force_changed": "Financing costs are affecting equipment decisions",
                "directly_affected": ["small manufacturers"],
                "unstated_affected": ["equipment suppliers"],
                "founder_decision_touched": "Whether to delay capital spending or renegotiate financing",
                "hedge_level": "possible",
            },
            "connections": connections,
        })

    def test_same_event_candidates_collapse_to_one_connection(self):
        self._seed_event_candidates()
        result = match_story(
            self.conn,
            2,
            model_call=lambda _prompt: self._multi_response([
                self._conn_item(3, "Stolen model code could raise security spending across AI labs", "breached a cloud testing environment and stole copies"),
                self._conn_item(4, "The confirmed theft could push rivals toward tighter model security", "attackers stole Gemini model code during a cyberattack"),
                self._conn_item(5, "Cheaper fuel could squeeze rivals that hedged at higher prices", "jet fuel prices declined for a third consecutive month"),
            ]),
        )
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["connections"], 2)
        saved = {r[0] for r in self.conn.execute("SELECT to_story_id FROM story_connections WHERE from_story_id = 2")}
        self.assertEqual(saved, {3, 5})

    def test_duplicate_hook_text_is_suppressed(self):
        self._seed_event_candidates()
        hook = "Higher costs could delay investment decisions across sectors"
        result = match_story(
            self.conn,
            2,
            model_call=lambda _prompt: self._multi_response([
                self._conn_item(3, hook, "breached a cloud testing environment and stole copies"),
                self._conn_item(5, hook, "jet fuel prices declined for a third consecutive month"),
            ]),
        )
        self.assertEqual(result["connections"], 1)

    def test_cloudflare_request_explicitly_disables_reasoning(self):
        response = Mock()
        response.json.return_value = {
            "success": True,
            "result": {"choices": [{"message": {"content": "{}"}}]},
        }
        with patch.dict(os.environ, {
            "CLOUDFLARE_API_TOKEN": "test-token",
            "CLOUDFLARE_ACCOUNT_ID": "test-account",
        }):
            with patch("matchmaker.requests.post", return_value=response) as post:
                output = _cloudflare_generate("test prompt")
        self.assertEqual(output, "{}")
        request_body = post.call_args.kwargs["json"]
        self.assertEqual(request_body["reasoning_effort"], "none")
        self.assertEqual(request_body["chat_template_kwargs"], {"enable_thinking": False})

    def test_backfill_retries_one_transient_model_timeout(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(
            """CREATE TABLE stories (
                id INTEGER PRIMARY KEY,
                headline TEXT,
                summary_60 TEXT,
                published_at TEXT,
                created_at TEXT,
                moderation_status TEXT DEFAULT 'approved',
                rss_category_slug TEXT DEFAULT 'business-economy'
            )"""
        )
        ensure_matchmaker_schema(conn)
        conn.execute(
            "INSERT INTO stories (id, headline, summary_60, published_at, created_at) VALUES (1, ?, ?, ?, ?)",
            ("A company reports rising business costs", "A sufficiently long summary about financing costs and business decisions.", "2026-12-30", "2026-12-30"),
        )
        conn.commit()

        @contextmanager
        def fake_db():
            yield conn

        with patch("database.db_connection", fake_db):
            with patch(
                "matchmaker.match_story",
                side_effect=[
                    requests.exceptions.ReadTimeout("transient timeout"),
                    {"status": "complete", "connections": 1},
                ],
            ) as match:
                result = backfill_matchmaker(1)

        self.assertEqual(match.call_count, 2)
        self.assertEqual(result["selected"], 1)
        self.assertEqual(result["completed"], 1)
        self.assertEqual(result["failed"], 0)
        self.assertEqual(result["story_ids"], [1])
        self.assertEqual(result["story_results"][0]["status"], "complete")
        conn.close()


    def test_backfill_walks_oldest_unindexed_stories_first(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(
            """CREATE TABLE stories (
                id INTEGER PRIMARY KEY,
                headline TEXT,
                summary_60 TEXT,
                published_at TEXT,
                created_at TEXT,
                moderation_status TEXT DEFAULT 'approved',
                rss_category_slug TEXT DEFAULT 'business-economy'
            )"""
        )
        ensure_matchmaker_schema(conn)
        summary = "A sufficiently long summary about financing costs and business decisions."

        def add(story_id, published, note_status=None, summary_text=summary):
            conn.execute(
                "INSERT INTO stories (id, headline, summary_60, published_at, created_at) VALUES (?, ?, ?, ?, ?)",
                (story_id, f"Company {story_id} reports rising business costs", summary_text, published, published),
            )
            if note_status:
                conn.execute(
                    "INSERT INTO story_index_notes (story_id, status) VALUES (?, ?)",
                    (story_id, note_status),
                )

        add(1, "2026-01-01")
        add(2, "2026-01-02")
        add(3, "2026-12-30")
        add(4, "2026-01-03", note_status="complete")
        add(5, "2025-12-31", summary_text="")
        add(6, "2026-01-04", note_status="pending")
        conn.commit()

        @contextmanager
        def fake_db():
            yield conn

        def fake_match(conn_arg, story_id, model_call=None):
            conn_arg.execute(
                "INSERT OR REPLACE INTO story_index_notes (story_id, status) VALUES (?, 'complete')",
                (story_id,),
            )
            conn_arg.commit()
            return {"status": "complete", "connections": 0}

        with patch("database.db_connection", fake_db):
            with patch("matchmaker.match_story", side_effect=fake_match):
                first = backfill_matchmaker(2)
                second = backfill_matchmaker(2)

        # Batch 1: oldest never-attempted stories (complete and
        # summary-less stories are skipped). Batch 2: the remaining
        # never-attempted story, then the pending retry.
        self.assertEqual(first["story_ids"], [1, 2])
        self.assertEqual(second["story_ids"], [3, 6])
        conn.close()


    def test_cloudflare_quota_429_raises_quota_exhausted(self):
        response = Mock(status_code=429)
        response.json.return_value = {
            "success": False,
            "errors": [{"code": 4006, "message": "you have used up your daily free allocation of 10,000 neurons"}],
        }
        with patch.dict(os.environ, {
            "CLOUDFLARE_API_TOKEN": "test-token",
            "CLOUDFLARE_ACCOUNT_ID": "test-account",
        }):
            with patch("matchmaker.requests.post", return_value=response):
                with self.assertRaises(MatchmakerQuotaExhausted):
                    _cloudflare_generate("test prompt")

    def test_backfill_stops_batch_on_quota_exhausted(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(
            """CREATE TABLE stories (
                id INTEGER PRIMARY KEY,
                headline TEXT,
                summary_60 TEXT,
                published_at TEXT,
                created_at TEXT,
                moderation_status TEXT DEFAULT 'approved',
                rss_category_slug TEXT DEFAULT 'business-economy'
            )"""
        )
        ensure_matchmaker_schema(conn)
        for story_id in (1, 2, 3):
            conn.execute(
                "INSERT INTO stories (id, headline, summary_60, published_at, created_at) VALUES (?, ?, ?, ?, ?)",
                (story_id, f"Company {story_id} reports rising business costs",
                 "A sufficiently long summary about financing costs and business decisions.",
                 f"2026-01-0{story_id}", f"2026-01-0{story_id}"),
            )
        conn.commit()

        @contextmanager
        def fake_db():
            yield conn

        with patch("database.db_connection", fake_db):
            with patch(
                "matchmaker.match_story",
                side_effect=[
                    {"status": "complete", "connections": 1},
                    MatchmakerQuotaExhausted("Workers AI quota exhausted (429)"),
                ],
            ) as match:
                result = backfill_matchmaker(50)

        self.assertEqual(match.call_count, 2)
        self.assertTrue(result["quota_exhausted"])
        self.assertEqual(result["failed"], 0)
        self.assertEqual(result["completed"], 1)
        self.assertEqual(
            [item["status"] for item in result["story_results"]],
            ["complete", "quota_exhausted"],
        )
        conn.close()


if __name__ == "__main__":
    unittest.main()
