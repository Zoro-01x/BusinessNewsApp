"""Batch 2: public reports + public notes, owner inbox gating, rate limits."""

import hashlib
import os
import sqlite3
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

import routers.reports as reports_module  # noqa: E402
from main import app  # noqa: E402

TOKEN = "test-token-123"


class ReportsNotesTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            "CREATE TABLE stories (id INTEGER PRIMARY KEY, headline TEXT, moderation_status TEXT)"
        )
        self.conn.execute(
            "INSERT INTO stories VALUES (1, 'Rates steady story', 'approved'), (2, 'Pending story', 'pending')"
        )
        self.conn.commit()

        @contextmanager
        def fake_db():
            yield self.conn

        self._patcher = patch.object(reports_module, "db_connection", fake_db)
        self._patcher.start()
        self._env = patch.dict(os.environ, {"ADMIN_TOKEN": TOKEN})
        self._env.start()
        self.client = TestClient(app, raise_server_exceptions=False)
        self.headers = {"x-admin-token": TOKEN}

    def tearDown(self):
        self._patcher.stop()
        self._env.stop()
        self.conn.close()

    # -- public report submission -------------------------------------------------
    def test_report_post_is_public_and_sanitized(self):
        resp = self.client.post("/reports", json={
            "message": "Button <b>broken</b> here",
            "url": "https://wordds.pages.dev/app",
            "storyId": 1,
            "context": {"viewport": "390x844", "theme": "dark"},
        })
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()["status"], "open")
        rows = self.conn.execute("SELECT message, story_id FROM reports").fetchall()
        self.assertEqual(rows[0]["message"], "Button broken here")
        self.assertEqual(rows[0]["story_id"], 1)

    def test_report_empty_message_rejected(self):
        resp = self.client.post("/reports", json={"message": "<i></i>"})
        self.assertEqual(resp.status_code, 422)

    # -- owner inbox gating ---------------------------------------------------------
    def test_reports_list_requires_token(self):
        self.client.post("/reports", json={"message": "hello inbox"})
        self.assertEqual(self.client.get("/reports").status_code, 401)
        self.assertEqual(
            self.client.get("/reports", headers={"x-admin-token": "wrong"}).status_code, 401
        )
        resp = self.client.get("/reports", headers=self.headers)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()[0]["message"], "hello inbox")

    def test_report_resolve_with_token(self):
        created = self.client.post("/reports", json={"message": "fix me"}).json()
        resp = self.client.patch(
            f"/reports/{created['id']}", json={"status": "resolved"}, headers=self.headers
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "resolved")
        self.assertEqual(
            self.client.patch(f"/reports/{created['id']}", json={"status": "resolved"}).status_code,
            401,
        )

    # -- public notes ---------------------------------------------------------------
    def test_public_note_defaults_name_and_sanitizes(self):
        resp = self.client.post("/stories/1/notes", json={"body": "Great <script>x</script> take"})
        self.assertEqual(resp.status_code, 201)
        note = resp.json()
        self.assertEqual(note["display_name"], "Reader")
        self.assertNotIn("<script>", note["body"])
        listed = self.client.get("/stories/1/notes")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()), 1)

    def test_note_on_missing_or_pending_story_404(self):
        self.assertEqual(
            self.client.post("/stories/999/notes", json={"body": "hi"}).status_code, 404
        )
        self.assertEqual(
            self.client.post("/stories/2/notes", json={"body": "hi"}).status_code, 404
        )

    def test_note_rate_limit(self):
        ip_hash = hashlib.sha256(b"testclient").hexdigest()[:16]
        from routers.reports import ensure_reader_tables

        ensure_reader_tables(self.conn)
        for _ in range(5):
            self.conn.execute(
                "INSERT INTO story_public_notes (story_id, display_name, body, ip_hash) VALUES (1, 'Reader', 'spam', ?)",
                (ip_hash,),
            )
        self.conn.commit()
        resp = self.client.post("/stories/1/notes", json={"body": "one more"})
        self.assertEqual(resp.status_code, 429)

    # -- owner notes moderation -----------------------------------------------------
    def test_owner_notes_list_hide_and_delete(self):
        note = self.client.post(
            "/stories/1/notes", json={"body": "moderate me", "display_name": "Observer"}
        ).json()
        self.assertEqual(self.client.get("/owner/notes").status_code, 401)
        owner = self.client.get("/owner/notes", headers=self.headers)
        self.assertEqual(owner.status_code, 200)
        self.assertEqual(owner.json()[0]["headline"], "Rates steady story")

        hidden = self.client.patch(
            f"/notes/{note['id']}", json={"status": "hidden"}, headers=self.headers
        )
        self.assertEqual(hidden.status_code, 200)
        self.assertEqual(self.client.get("/stories/1/notes").json(), [])

        deleted = self.client.delete(f"/notes/{note['id']}", headers=self.headers)
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(
            self.client.delete(f"/notes/{note['id']}", headers=self.headers).status_code, 404
        )


if __name__ == "__main__":
    unittest.main()
