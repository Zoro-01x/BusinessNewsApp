"""Tests for the authenticated, read-only database MCP endpoint."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient
from main import app
from routers import turso_mcp


class TursoMcpTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)
        self.headers = {"x-admin-token": "test-admin-token"}
        self.env = patch.dict(os.environ, {"ADMIN_TOKEN": "test-admin-token"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def rpc(self, method, params=None, request_id=1):
        return self.client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}},
            headers=self.headers,
        )

    def test_requires_admin_token(self):
        response = self.client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        self.assertEqual(response.status_code, 401)

    def test_lists_only_readonly_tools(self):
        response = self.rpc("tools/list")
        self.assertEqual(response.status_code, 200)
        names = {tool["name"] for tool in response.json()["result"]["tools"]}
        self.assertEqual(names, {"list_tables", "describe_table", "query_readonly"})

    def test_query_tool_rejects_mutations(self):
        with self.assertRaisesRegex(ValueError, "single SELECT"):
            turso_mcp._run_tool("query_readonly", {"sql": "DELETE FROM stories"})

    def test_query_tool_rejects_multiple_statements(self):
        with self.assertRaisesRegex(ValueError, "single SELECT"):
            turso_mcp._run_tool("query_readonly", {"sql": "SELECT 1; SELECT 2"})

    def test_query_tool_rejects_mutation_keyword_in_select(self):
        with self.assertRaisesRegex(ValueError, "prohibited"):
            turso_mcp._run_tool("query_readonly", {"sql": "SELECT load_extension('x')"})

    def test_unknown_tool_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown tool"):
            turso_mcp._run_tool("arbitrary_sql", {"sql": "SELECT 1"})


if __name__ == "__main__":
    unittest.main()
