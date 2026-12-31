"""Manual moderation approval fails closed on gate-violating summaries."""
import os
import sqlite3
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

import routers.moderation as moderation_module  # noqa: E402
from main import app  # noqa: E402

VALID_45 = (
    "The company reported stronger quarterly revenue on Tuesday as demand improved "
    "across regions and disciplined cost control helped protect margins during the "
    "period while analysts noted hiring plans remain cautious as firms await clearer "
    "signals on interest rates in the coming financial year ahead today."
)


class ModerationGateTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            "CREATE TABLE stories (id INTEGER PRIMARY KEY, headline TEXT, summary_60 TEXT, "
            "moderation_status TEXT, updated_at TEXT)"
        )
        self.conn.execute(
            "INSERT INTO stories VALUES (1, 'Short summary story', "
            "'The central bank raised rates today.', 'pending', '')"
        )
        self.conn.execute(
            "INSERT INTO stories VALUES (2, 'Valid summary story', ?, 'pending', '')",
            (VALID_45,),
        )
        self.conn.commit()

        @contextmanager
        def fake_db():
            yield self.conn

        self._patcher = patch.object(moderation_module, "db_connection", fake_db)
        self._patcher.start()
        self._env = patch.dict(os.environ, {"ADMIN_TOKEN": "test-token-123"})
        self._env.start()
        self.client = TestClient(app, raise_server_exceptions=False)
        self.headers = {"x-admin-token": "test-token-123"}

    def tearDown(self):
        self._patcher.stop()
        self._env.stop()
        self.conn.close()

    def test_approve_blocked_when_summary_fails_gate(self):
        response = self.client.post("/moderation/1/approve", headers=self.headers)
        self.assertEqual(response.status_code, 409)
        self.assertIn("summary gate failed: word_count_under", response.json()["detail"])
        status = self.conn.execute(
            "SELECT moderation_status FROM stories WHERE id = 1"
        ).fetchone()[0]
        self.assertEqual(status, "pending")

    def test_approve_succeeds_with_gate_passing_summary(self):
        response = self.client.post("/moderation/2/approve", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        status = self.conn.execute(
            "SELECT moderation_status FROM stories WHERE id = 2"
        ).fetchone()[0]
        self.assertEqual(status, "approved")

    def test_approve_missing_story_404(self):
        response = self.client.post("/moderation/999/approve", headers=self.headers)
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
