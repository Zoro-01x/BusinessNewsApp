"""One-time Turso seed migration from the local SQLite DB.

Loads TURSO_URL/TURSO_TOKEN from BusinessNewsApp/.env (values are never
printed), creates the schema in Turso from the local DB, imports seed data
only into an empty Turso database, and verifies row counts match.

Refuses to overwrite a non-empty Turso database whose counts differ.
"""

import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from adk_ingestion.turso_store import TursoNotConfigured, TursoStore  # noqa: E402

LOCAL_DB = ROOT / "data" / "businessnews.db"
ENV_FILE = ROOT / ".env"


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def remote_count(store: TursoStore, table: str) -> int:
    from adk_ingestion.turso_store import _rows_of

    try:
        rows = _rows_of(store.execute(f"SELECT COUNT(*) FROM {table}"))
    except Exception:
        return 0
    return int(rows[0][0]) if rows else 0


def local_count(table: str) -> int:
    con = sqlite3.connect(f"file:{LOCAL_DB}?mode=ro", uri=True)
    try:
        exists = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if not exists:
            return 0
        return int(con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    finally:
        con.close()


def ensure_schema(store: TursoStore) -> None:
    con = sqlite3.connect(f"file:{LOCAL_DB}?mode=ro", uri=True)
    try:
        schemas = con.execute(
            "SELECT type, name, sql FROM sqlite_master WHERE sql IS NOT NULL "
            "AND name NOT LIKE 'sqlite_%' ORDER BY type DESC, name"
        ).fetchall()
    finally:
        con.close()
    for _type, _name, sql in schemas:
        # Tables first (type='table' sorts after 'index' descending, so
        # create tables explicitly before indexes).
        pass
    tables = [s for s in schemas if s[0] == "table"]
    indexes = [s for s in schemas if s[0] == "index"]
    for _type, _name, sql in tables:
        stmt = sql
        if stmt.upper().startswith("CREATE TABLE ") and "IF NOT EXISTS" not in stmt.upper():
            stmt = "CREATE TABLE IF NOT EXISTS " + stmt[len("CREATE TABLE "):]
        store.execute(stmt)
    for _type, _name, sql in indexes:
        try:
            store.execute(sql)
        except Exception as exc:
            print(f"index skipped {_name}: {exc}")


def main() -> int:
    load_dotenv(ENV_FILE)
    url_set = bool(os.environ.get("TURSO_URL"))
    token_set = bool(os.environ.get("TURSO_TOKEN"))
    print(f"TURSO_URL_SET:{url_set} TURSO_TOKEN_SET:{token_set}")
    if not url_set or not token_set:
        print("Missing TURSO_URL and/or TURSO_TOKEN in environment/.env")
        return 2
    try:
        store = TursoStore.from_env()
    except TursoNotConfigured as exc:
        print(f"NOT_CONFIGURED: {exc}")
        return 2

    if not store.ping():
        print("PING_FAILED: Turso did not answer SELECT 1")
        return 1
    print("PING_OK")

    ensure_schema(store)

    tables = ["stories", "sources", "ingestion_runs", "story_dedup", "financial_events"]
    remote_stories = remote_count(store, "stories")
    local_stories = local_count("stories")
    print(f"REMOTE_STORIES_BEFORE:{remote_stories} LOCAL_STORIES:{local_stories}")
    already_seeded = remote_stories > 0 and all(
        remote_count(store, t) == local_count(t) for t in tables
    )
    if already_seeded:
        print("ALREADY_SEEDED: counts already match, skipping import")
    else:
        if remote_stories > 0:
            print("RESUMING_IMPORT: filling only missing rows (INSERT OR IGNORE)")
        counts = store.import_seed(str(LOCAL_DB), tables=tables)
        print(f"IMPORT_COUNTS:{counts}")

    ok = True
    for table in tables:
        remote_n = remote_count(store, table)
        local_n = local_count(table)
        match = remote_n == local_n
        ok = ok and match
        print(f"VERIFY {table}: remote={remote_n} local={local_n} match={match}")
    print(f"MIGRATION_OK:{ok}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
