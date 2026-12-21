#!/usr/bin/env python3
"""Read-only Turso/libSQL HTTP pipeline export.

Credentials are read only from environment variables and are never printed.
Exports schema and all table rows to JSONL with counts and SHA-256 checksums.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
from pathlib import Path

import httpx


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name)


def encode_value(value):
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "integer", "value": str(int(value))}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"type": "blob", "base64": base64.b64encode(bytes(value)).decode("ascii")}
    return {"type": "text", "value": str(value)}


def decode_cell(cell):
    kind = cell.get("type")
    value = cell.get("value")
    if kind == "null" or value is None:
        return None
    if kind == "integer":
        return int(value)
    if kind == "float":
        return float(value)
    if kind == "blob":
        return {"__type__": "bytes", "base64": cell.get("base64", "")}
    return value


def execute(endpoint: str, token: str, sql: str):
    payload = {
        "requests": [
            {"type": "execute", "stmt": {"sql": sql, "args": []}},
            {"type": "close"},
        ]
    }
    response = httpx.post(
        endpoint,
        json=payload,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        timeout=60,
    )
    response.raise_for_status()
    body = response.json()
    results = body.get("results", [])
    for item in results:
        if item.get("type") == "error":
            error = item.get("error") or {}
            raise RuntimeError(f"Turso query failed: {error.get('message', 'unknown database error')}")
    if not results:
        raise RuntimeError("Turso returned no result for a read query.")
    result = (results[0].get("response") or {}).get("result") or {}
    columns = [col.get("name") or "" for col in (result.get("cols") or [])]
    rows = [[decode_cell(cell) for cell in row] for row in (result.get("rows") or [])]
    return columns, rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="turso-export")
    args = parser.parse_args()

    raw_url = os.environ.get("TURSO_URL", "").strip()
    token = os.environ.get("TURSO_TOKEN", "").strip()
    if not raw_url or not token:
        raise SystemExit("Missing TURSO_URL or TURSO_TOKEN GitHub Actions secret.")

    host = raw_url.split("://", 1)[-1].strip().strip("/")
    endpoint = f"https://{host}/v2/pipeline"
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)

    schema_cols, schema_rows = execute(
        endpoint,
        token,
        "SELECT type, name, tbl_name, sql FROM sqlite_master "
        "WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' "
        "ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 "
        "WHEN 'trigger' THEN 2 WHEN 'view' THEN 3 ELSE 4 END, name",
    )
    schema = [
        {"type": row[0], "name": row[1], "table": row[2], "sql": row[3]}
        for row in schema_rows
    ]
    (out / "schema.json").write_text(
        json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    _, table_rows = execute(
        endpoint,
        token,
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name",
    )
    manifest = {"format": "turso-jsonl-export-v1", "tables": [], "schema_objects": len(schema)}

    for (table_name,) in table_rows:
        quoted = '"' + table_name.replace('"', '""') + '"'
        columns, rows = execute(endpoint, token, f"SELECT * FROM {quoted}")
        filename = safe_name(table_name) + ".jsonl"
        path = out / filename
        digest = hashlib.sha256()
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            for row in rows:
                record = {columns[i]: row[i] for i in range(len(columns))}
                line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
                handle.write(line + "\n")
                digest.update((line + "\n").encode("utf-8"))
        manifest["tables"].append({
            "name": table_name,
            "file": filename,
            "columns": columns,
            "row_count": len(rows),
            "sha256": digest.hexdigest(),
        })
        print(f"Exported table {table_name}: {len(rows)} rows")

    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Export complete: {len(manifest['tables'])} tables, {len(schema)} schema objects.")


if __name__ == "__main__":
    main()
