"""Turso (libSQL) persistence for the ADK ingestion pipeline.

Step 1 of the approved migration: real dedupe lookup, story storage, dedup
records, ingestion-run logging, and one-time seed import from the current
SQLite DB. Credentials come from TURSO_URL / TURSO_TOKEN environment
variables (Secret Manager in deployment) — never from code or git.

The libSQL client is duck-typed (execute(sql, args) -> result.rows) so unit
tests run against a fake client with no network and no Turso account.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional


class TursoNotConfigured(RuntimeError):
    pass


def _now_storage() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")


def _rows_of(result: Any) -> List[tuple]:
    rows = getattr(result, "rows", None)
    if rows is None:
        return []
    out = []
    for row in rows:
        try:
            out.append(tuple(row))
        except TypeError:
            out.append((row,))
    return out


class TursoStore:
    def __init__(self, url: str = "", token: str = "", client: Any = None):
        self.url = url
        self.token = token
        self._client = client

    @classmethod
    def from_env(cls) -> "TursoStore":
        url = os.environ.get("TURSO_URL") or os.environ.get("BUSINESSNEWS_TURSO_URL", "")
        token = os.environ.get("TURSO_TOKEN") or os.environ.get("BUSINESSNEWS_TURSO_TOKEN", "")
        if not url or not token:
            raise TursoNotConfigured("TURSO_URL/TURSO_TOKEN environment variables are not set")
        return cls(url=url, token=token)

    def _get_client(self):
        if self._client is not None:
            return self._client
        try:
            import libsql_client
        except ImportError as exc:
            raise TursoNotConfigured(
                "libsql_client is not installed. Install with: pip install libsql-client"
            ) from exc
        self._client = libsql_client.create_client(url=self.url, auth_token=self.token)
        return self._client

    def _execute(self, sql: str, args: Iterable[Any] = ()):
        return self._get_client().execute(sql, list(args))

    def exists(self, dedupe_key: str, guid: str = "") -> bool:
        """True if a story with this normalized-link hash is already stored."""
        if not dedupe_key:
            return False
        result = self._execute(
            "SELECT 1 FROM story_dedup WHERE source_url_hash = ? LIMIT 1", [dedupe_key]
        )
        return len(_rows_of(result)) > 0

    def store_records(self, records: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
        """Insert finished records plus their dedup rows. Returns {'stored': n}."""
        stored = 0
        for record in records:
            self._execute(
                "INSERT INTO stories "
                "(headline, summary_60, why_it_matters, source_url, source_name, author, "
                "published_at, content, image_url, image_source, image_fetched_at, "
                "moderation_status, is_breaking, rss_category_slug, rss_subcategory_slug, "
                "rss_taxonomy_version, impact_tags) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'approved', 0, ?, ?, ?, ?)",
                [
                    record.get("title", ""),
                    record.get("summary_60", ""),
                    "",
                    record.get("source_url") or record.get("link", ""),
                    record.get("source_name", ""),
                    record.get("author", ""),
                    record.get("published_at", ""),
                    record.get("body_text") or record.get("description", ""),
                    record.get("image_url", ""),
                    record.get("image_source", ""),
                    record.get("image_fetched_at", ""),
                    record.get("category_slug", ""),
                    record.get("subcategory_slug", ""),
                    record.get("taxonomy_version", 0),
                    record.get("impact_tags") if isinstance(record.get("impact_tags"), str) else str(record.get("impact_tags") or "[]"),
                ],
            )
            id_rows = _rows_of(self._execute("SELECT last_insert_rowid()"))
            story_id = id_rows[0][0] if id_rows else None
            self._execute(
                "INSERT INTO story_dedup (story_id, source_url_hash, title_hash) VALUES (?, ?, ?)",
                [
                    story_id,
                    record.get("dedupe_key", ""),
                    hashlib.sha256(str(record.get("title", "")).encode("utf-8")).hexdigest(),
                ],
            )
            stored += 1
        return {"stored": stored}

    def record_run(
        self,
        source_id: Optional[Any] = None,
        status: str = "completed",
        articles_found: int = 0,
        articles_processed: int = 0,
        errors_count: int = 0,
        error_details: str = "",
        started_at: str = "",
    ) -> None:
        self._execute(
            "INSERT INTO ingestion_runs "
            "(source_id, started_at, completed_at, articles_found, articles_processed, errors_count, error_details, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                source_id,
                started_at or _now_storage(),
                _now_storage(),
                int(articles_found),
                int(articles_processed),
                int(errors_count),
                error_details,
                status,
            ],
        )

    def import_seed(self, sqlite_path: str, tables: Iterable[str] = ("stories", "sources", "ingestion_runs", "story_dedup")) -> Dict[str, int]:
        """Copy rows from a local SQLite DB into Turso, preserving ids/columns."""
        counts: Dict[str, int] = {}
        con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
        try:
            for table in tables:
                cols = [c[1] for c in con.execute(f"PRAGMA table_info({table})").fetchall()]
                if not cols:
                    counts[table] = 0
                    continue
                col_sql = ", ".join(cols)
                placeholders = ", ".join("?" for _ in cols)
                rows = con.execute(f"SELECT {col_sql} FROM {table}").fetchall()
                for row in rows:
                    self._execute(f"INSERT INTO {table} ({col_sql}) VALUES ({placeholders})", list(row))
                counts[table] = len(rows)
        finally:
            con.close()
        return counts
