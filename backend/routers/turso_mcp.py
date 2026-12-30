"""Stateless, read-only MCP endpoint for inspecting BusinessNewsApp's database.

Authentication: Authorization: Bearer $ADMIN_TOKEN (or X-Admin-Token).
Only metadata operations and single SELECT statements are exposed.
"""
import re
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from database import db_connection

router = APIRouter()


def _json_value(value: Any):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _rows(cursor):
    columns = [d[0] for d in (cursor.description or [])]
    return [
        {columns[i]: _json_value(row[i]) for i in range(min(len(columns), len(row)))}
        for row in cursor.fetchall()
    ]


def _run_tool(name: str, arguments: dict):
    if name == "list_tables":
        with db_connection() as conn:
            cur = conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            return _rows(cur)

    if name == "describe_table":
        table = str(arguments.get("table", "")).strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", table):
            raise ValueError("Invalid table name.")
        with db_connection() as conn:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (table,),
            ).fetchone()
            if not exists:
                raise ValueError("Table not found.")
            cur = conn.execute(f"PRAGMA table_info({table})")
            return _rows(cur)

    if name == "query_readonly":
        sql = str(arguments.get("sql", "")).strip()
        if not sql or len(sql) > 5000:
            raise ValueError("Provide a SQL query up to 5,000 characters.")
        # Permit exactly one SELECT statement. Block mutation, DDL, PRAGMA,
        # attach/detach, and common side-effect or extension entry points.
        normalized = re.sub(r"/\*[\s\S]*?\*/|--[^\n]*", " ", sql).strip()
        normalized = normalized.rstrip(";").strip()
        if ";" in normalized or not re.match(r"(?is)^select\b", normalized):
            raise ValueError("Only a single SELECT statement is permitted.")
        forbidden = re.compile(
            r"(?is)\b(insert|update|delete|replace|upsert|create|alter|drop|"
            r"attach|detach|pragma|vacuum|reindex|analyze|begin|commit|rollback|"
            r"savepoint|release|load_extension)\b"
        )
        if forbidden.search(normalized):
            raise ValueError("The query contains a prohibited SQL operation.")
        # Wrap the user's SELECT so the database itself caps work returned
        # to this endpoint. This is safer than fetching an unbounded result
        # and truncating only after it has crossed the network.
        bounded_sql = f"SELECT * FROM ({normalized}) AS readonly_result LIMIT 101"
        with db_connection() as conn:
            cur = conn.execute(bounded_sql)
            result = _rows(cur)
        return {
            "row_count": min(len(result), 100),
            "truncated": len(result) > 100,
            "rows": result[:100],
        }

    raise ValueError("Unknown tool.")


TOOLS = [
    {
        "name": "list_tables",
        "description": "List all user tables in the BusinessNewsApp Turso database.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "describe_table",
        "description": "Describe columns and primary-key metadata for one database table.",
        "inputSchema": {
            "type": "object",
            "properties": {"table": {"type": "string"}},
            "required": ["table"],
            "additionalProperties": False,
        },
    },
    {
        "name": "query_readonly",
        "description": "Run one read-only SELECT query. Returns at most 100 rows; no writes or DDL are allowed.",
        "inputSchema": {
            "type": "object",
            "properties": {"sql": {"type": "string"}},
            "required": ["sql"],
            "additionalProperties": False,
        },
    },
]


@router.post("/mcp")
async def mcp_endpoint(request: Request):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"jsonrpc": "2.0", "error": {"code": -32700, "message": "Parse error"}, "id": None}, status_code=400)

    if not isinstance(body, dict) or body.get("jsonrpc") != "2.0":
        return JSONResponse({"jsonrpc": "2.0", "error": {"code": -32600, "message": "Invalid request"}, "id": None}, status_code=400)

    method = body.get("method")
    request_id = body.get("id")
    if method == "notifications/initialized":
        return JSONResponse({}, status_code=202)
    if method == "initialize":
        return JSONResponse({
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": "2025-03-26",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "businessnews-readonly-db", "version": "1.0.0"},
            },
        })
    if method == "ping":
        return JSONResponse({"jsonrpc": "2.0", "id": request_id, "result": {}})
    if method == "tools/list":
        return JSONResponse({"jsonrpc": "2.0", "id": request_id, "result": {"tools": TOOLS}})
    if method == "tools/call":
        params = body.get("params") or {}
        try:
            result = _run_tool(str(params.get("name", "")), params.get("arguments") or {})
            return JSONResponse({
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {"content": [{"type": "text", "text": __import__("json").dumps(result, ensure_ascii=False)}], "isError": False},
            })
        except Exception as exc:
            return JSONResponse({
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {"content": [{"type": "text", "text": str(exc)}], "isError": True},
            })
    return JSONResponse({"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "Method not found"}})
