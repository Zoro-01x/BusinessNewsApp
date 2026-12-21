#!/usr/bin/env python3
"""Read-only export of a Turso/libSQL database to JSONL files.

Credentials are read only from environment variables and are never printed.
The export contains schema SQL, per-table JSONL rows, and a manifest with
row counts and SHA-256 checksums. It does not write to the source database.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path

from libsql_client import create_client_sync


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name)


def json_value(value):
    if isinstance(value, (bytes, bytearray, memoryview)):
        import base64
        return {"__type__": "bytes", "base64": base64.b64encode(bytes(value)).decode("ascii")}
    return value


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="turso-export")
    args = parser.parse_args()

    url = os.environ.get("TURSO_URL")
    token = os.environ.get("TURSO_TOKEN")
    if not url or not token:
        raise SystemExit("Missing TURSO_URL or TURSO_TOKEN GitHub Actions secret.")

    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)

    client = create_client_sync(url=url, auth_token=token)
    try:
        schema_result = client.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master "
            "WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' "
            "ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'index' THEN 1 "
            "WHEN 'trigger' THEN 2 WHEN 'view' THEN 3 ELSE 4 END, name"
        )
        schema = [
            {"type": r[0], "name": r[1], "table": r[2], "sql": r[3]}
            for r in schema_result.rows
        ]
        (out / "schema.json").write_text(
            json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        tables = client.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).rows

        manifest = {
            "format": "turso-jsonl-export-v1",
            "tables": [],
            "schema_objects": len(schema),
        }

        for (table_name,) in tables:
            # Quote SQLite identifiers by doubling embedded double quotes.
            quoted = '"' + table_name.replace('"', '""') + '"'
            result = client.execute(f"SELECT * FROM {quoted}")
            columns = list(result.columns)
            filename = safe_name(table_name) + ".jsonl"
            path = out / filename
            digest = hashlib.sha256()
            count = 0
            with path.open("w", encoding="utf-8", newline="\n") as handle:
                for row in result.rows:
                    record = {columns[i]: json_value(row[i]) for i in range(len(columns))}
                    line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
                    handle.write(line + "\n")
                    digest.update((line + "\n").encode("utf-8"))
                    count += 1
            manifest["tables"].append({
                "name": table_name,
                "file": filename,
                "columns": columns,
                "row_count": count,
                "sha256": digest.hexdigest(),
            })
            print(f"Exported table {table_name}: {count} rows")

        (out / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"Export complete: {len(manifest['tables'])} tables, "
              f"{manifest['schema_objects']} schema objects.")
    finally:
        client.close()


if __name__ == "__main__":
    main()
