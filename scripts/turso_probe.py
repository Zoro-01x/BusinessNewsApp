"""Capability probe for the Turso database (read-mostly; one temp row cleanup)."""

import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

for line in (ROOT / ".env").read_text().splitlines():
    if "=" in line and not line.strip().startswith("#"):
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())

from adk_ingestion.turso_store import TursoStore, _rows_of  # noqa: E402


def probe(store: TursoStore, label: str, sql: str, args=None):
    try:
        rows = _rows_of(store.execute(sql, args or []))
        print(f"{label}: OK rows={rows[:3]}")
        return rows
    except Exception as exc:
        print(f"{label}: FAIL {type(exc).__name__} {str(exc)[:220]}")
        return None


store = TursoStore.from_env()
print("PING:", store.ping())
probe(store, "REGEXP", r"SELECT 'abc def' REGEXP 'b c d' AS a, 'xx rates,yy' REGEXP 'rates' AS b")
probe(store, "REGEXP_ALNUM_CLASS", r"SELECT 'abc' REGEXP '^[[:alpha:]]+$' AS a")
probe(store, "PRAGMA_TABLE_INFO_FN", "SELECT name FROM pragma_table_info('stories') LIMIT 3")
probe(store, "GLOB", "SELECT '2026-12-16 09:00:00' GLOB '*[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9]*' AS a")
probe(store, "WINDOW_FUNCTION", "SELECT ROW_NUMBER() OVER (ORDER BY id) rn, id FROM stories LIMIT 2")
probe(store, "GROUP_CONCAT", "SELECT GROUP_CONCAT(d.slug, ',') FROM impact_dimensions d LIMIT 1")
probe(store, "INSERT_RETURNING_LASTROWID", "INSERT INTO ingestion_runs (source_id, status) VALUES (NULL, 'probe') RETURNING id")
probe(store, "INSERT_OR_IGNORE_DUP", "INSERT OR IGNORE INTO sources (name, rss_url, enabled) VALUES ('probe-source', 'https://probe.example/x', 0)")
probe(store, "DELETE_PROBE", "DELETE FROM ingestion_runs WHERE status = 'probe'")
probe(store, "CLEANUP_SOURCES", "DELETE FROM sources WHERE name = 'probe-source'")
probe(store, "COUNT_AFTER_CLEANUP", "SELECT COUNT(*) FROM ingestion_runs WHERE status = 'probe'")
