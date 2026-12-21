#!/usr/bin/env python3
"""Convert the verified Turso JSONL export into a D1-compatible SQL import."""
from __future__ import annotations
import base64, json, pathlib, sys

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "turso-export")
manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
schema = json.loads((root / "schema.json").read_text(encoding="utf-8"))

def ident(s: str) -> str:
    return '"' + s.replace('"', '""') + '"'

def literal(v):
    if v is None: return "NULL"
    if isinstance(v, bool): return "1" if v else "0"
    if isinstance(v, (int, float)): return str(v)
    if isinstance(v, dict) and v.get("__type__") == "bytes":
        return "X'" + base64.b64decode(v["base64"]).hex() + "'"
    return "'" + str(v).replace("'", "''") + "'"

# Create all tables first, then populate in FK-safe order, then indexes.
tables = [x for x in schema if x["type"] == "table"]
indexes = [x for x in schema if x["type"] == "index"]
triggers = [x for x in schema if x["type"] == "trigger"]
views = [x for x in schema if x["type"] == "view"]
data = {x["name"]: x for x in manifest["tables"]}
order = [
 "categories", "industries", "impact_dimensions", "sources",
 "stories", "article_summaries", "analyses", "financial_events",
 "ingestion_jobs", "ingestion_runs", "story_categories",
 "story_impact_tags", "story_industries", "story_dedup",
 "analyses", "article_summaries"
]
lines = [
 "-- BusinessNewsApp Turso to Cloudflare D1 import",
]
for item in tables:
    lines.append(item["sql"].rstrip(";") + ";")
for name in order + [x["name"] for x in manifest["tables"] if x["name"] not in order]:
    meta = data.get(name)
    if not meta: continue
    cols = meta["columns"]
    path = root / meta["file"]
    with path.open(encoding="utf-8") as f:
        for raw in f:
            row = json.loads(raw)
            vals = ", ".join(literal(row.get(c)) for c in cols)
            lines.append(f"INSERT INTO {ident(name)} ({', '.join(ident(c) for c in cols)}) VALUES ({vals});")
for item in indexes + triggers + views:
    if item.get("sql"):
        lines.append(item["sql"].rstrip(";") + ";")
out = pathlib.Path("businessnews-d1-import.sql")
out.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"Generated {out.name}: {out.stat().st_size} bytes")
print(f"Tables: {len(tables)}; indexes: {len(indexes)}; rows: {sum(x['row_count'] for x in manifest['tables'])}")
