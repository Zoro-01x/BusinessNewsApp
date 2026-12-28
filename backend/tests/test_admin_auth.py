"""Admin-token middleware tests: public reads stay open, writes are closed.

Run from the backend directory:  python -m unittest discover -s tests -v
"""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402


class AdminAuthTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_health_is_public(self):
        with patch.dict(os.environ, {"ADMIN_TOKEN": "test-token-123"}):
            self.assertEqual(self.client.get("/health").status_code, 200)

    def test_post_without_token_is_401(self):
        with patch.dict(os.environ, {"ADMIN_TOKEN": "test-token-123"}):
            resp = self.client.post("/sources", json={})
            self.assertEqual(resp.status_code, 401)

    def test_post_with_token_passes_auth(self):
        with patch.dict(os.environ, {"ADMIN_TOKEN": "test-token-123"}):
            resp = self.client.post(
                "/sources", json={}, headers={"x-admin-token": "test-token-123"}
            )
            self.assertNotEqual(resp.status_code, 401)

    def test_wrong_token_is_401(self):
        with patch.dict(os.environ, {"ADMIN_TOKEN": "test-token-123"}):
            resp = self.client.post(
                "/sources", json={}, headers={"x-admin-token": "wrong"}
            )
            self.assertEqual(resp.status_code, 401)

    def test_moderation_read_requires_token(self):
        with patch.dict(os.environ, {"ADMIN_TOKEN": "test-token-123"}):
            self.assertEqual(self.client.get("/moderation/pending").status_code, 401)
            resp = self.client.get(
                "/moderation/pending", headers={"x-admin-token": "test-token-123"}
            )
            self.assertNotEqual(resp.status_code, 401)

    def test_ops_status_is_public_read_only_endpoint(self):
        with patch.dict(os.environ, {"ADMIN_TOKEN": "test-token-123"}):
            response = self.client.get("/ops/status")
            self.assertNotEqual(response.status_code, 401)
            response_with_token = self.client.get(
                "/ops/status", headers={"x-admin-token": "test-token-123"}
            )
            self.assertNotEqual(response_with_token.status_code, 401)

    def test_fail_closed_when_token_unset(self):
        with patch.dict(os.environ, {"ADMIN_TOKEN": ""}):
            resp = self.client.post("/sources", json={})
            self.assertEqual(resp.status_code, 401)


if __name__ == "__main__":
    unittest.main()
