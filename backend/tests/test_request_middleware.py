"""Request middleware regression tests: best-effort write limits and safe JSON logs."""

import io
import json
import logging
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from main import app, request_logger  # noqa: E402


class RequestMiddlewareTests(unittest.TestCase):
    def setUp(self):
        app.state.rate_limit_buckets = {}
        self.client = TestClient(app, raise_server_exceptions=False)

    def test_non_ingestion_posts_are_limited_per_process(self):
        for _ in range(30):
            response = self.client.post("/sources")
            self.assertEqual(response.status_code, 401)
        limited = self.client.post("/sources")
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(limited.headers.get("retry-after"), "60")

    def test_rss_ingestion_is_exempt_from_rate_limit(self):
        for _ in range(35):
            response = self.client.post("/ingest")
            self.assertEqual(response.status_code, 401)
        self.assertNotEqual(response.status_code, 429)

    def test_public_reads_and_health_are_not_rate_limited(self):
        for _ in range(35):
            self.assertNotEqual(self.client.get("/health").status_code, 429)
            self.assertNotEqual(self.client.get("/categories").status_code, 429)

    def test_request_logs_are_json_and_exclude_secrets(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(logging.Formatter("%(message)s"))
        # The production handler formats the request_event as JSON. Use the
        # same formatter here to verify the actual structured payload.
        from main import JsonRequestFormatter
        handler.setFormatter(JsonRequestFormatter())
        request_logger.addHandler(handler)
        try:
            secret = "do-not-log-this-token"
            response = self.client.get(
                "/health",
                headers={"Authorization": f"Bearer {secret}", "X-Admin-Token": secret},
            )
            self.assertEqual(response.status_code, 200)
        finally:
            request_logger.removeHandler(handler)

        logged = stream.getvalue().strip().splitlines()
        self.assertTrue(logged)
        event = json.loads(logged[-1])
        self.assertEqual(event["event"], "http_request")
        self.assertEqual(event["method"], "GET")
        self.assertEqual(event["path"], "/health")
        self.assertEqual(event["status_code"], 200)
        self.assertGreaterEqual(event["duration_ms"], 0)
        self.assertNotIn(secret, stream.getvalue())


if __name__ == "__main__":
    unittest.main()
