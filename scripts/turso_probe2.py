"""Probe 2: last_insert_rowid semantics and constraint-violation error text."""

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

store = TursoStore.from_env()

r = store.execute("INSERT INTO ingestion_runs (source_id, status) VALUES (NULL, 'probe2') RETURNING id")
print("RETURNING_ID:", _rows_of(r))

r2 = store.execute("SELECT last_insert_rowid()")
print("LAST_INSERT_ROWID_SAME_SESSION:", _rows_of(r2))

try:
    store.execute("INSERT INTO stories (headline, source_url) VALUES ('dup probe', 'https://dup-probe.example/x')")
    store.execute("INSERT INTO stories (headline, source_url) VALUES ('dup probe', 'https://dup-probe.example/x')")
    print("DUP_INSERT: unexpectedly succeeded")
except Exception as exc:
    print("DUP_INSERT_ERROR:", type(exc).__name__, str(exc)[:250])

store.execute("DELETE FROM ingestion_runs WHERE status='probe2'")
store.execute("DELETE FROM stories WHERE source_url='https://dup-probe.example/x'")
print("CLEANUP_DONE")
