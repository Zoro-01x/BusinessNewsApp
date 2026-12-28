"""Turso (libSQL HTTP) adapter exposing a sqlite3-like connection.

Selected via BUSINESSNEWS_DB=turso with TURSO_URL / TURSO_TOKEN set. Keeps
the rest of the codebase (db_connection context manager, cursor usage,
sqlite3.Row-style row access, lastrowid, PRAGMAs, create_function) working
unchanged over Turso's HTTP pipeline API.

Limitations (documented, not silent):
- Each statement auto-commits; commit()/rollback() are no-ops.
- create_function is a no-op (queries must not rely on UDFs; the story
  router now uses SQL equivalents — see routers/stories.py).
- PRAGMAs other than table_info are accepted and ignored.
- Constraint-violation errors are re-raised as sqlite3.IntegrityError so
  existing except-clauses keep working.
"""

from __future__ import annotations

import os
import re as _re
import sqlite3
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple


class TursoRow:
    """sqlite3.Row-like: integer and string indexing, keys(), dict(row)."""

    __slots__ = ("_keys", "_values")

    def __init__(self, keys: List[str], values: List[Any]):
        self._keys = keys
        self._values = values

    def keys(self) -> List[str]:
        return list(self._keys)

    def __len__(self) -> int:
        return len(self._values)

    def __iter__(self) -> Iterator[Any]:
        return iter(self._values)

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        if isinstance(key, slice):
            return self._values[key]
        try:
            return self._values[self._keys.index(key)]
        except ValueError:
            raise IndexError(f"No item named {key!r}") from None

    def __eq__(self, other):
        if isinstance(other, TursoRow):
            return self._values == other._values and self._keys == other._keys
        return NotImplemented

    def __repr__(self):
        return f"TursoRow({list(zip(self._keys, self._values))!r})"


class TursoCursor:
    def __init__(self, conn: "TursoConnection"):
        self._conn = conn
        self._rows: List[Any] = []
        self._pos = 0
        self.description: Optional[List[Tuple]] = None
        self.lastrowid: Optional[int] = None

    def execute(self, sql: str, params: Iterable[Any] = ()) -> "TursoCursor":
        sql_stripped = sql.strip()
        lowered = sql_stripped.lower()
        params = list(params)
        is_insert = lowered.startswith("insert") or lowered.startswith("upsert")
        if lowered.startswith("pragma"):
            return self._execute_pragma(sql_stripped)
        pipeline: List[Dict[str, Any]] = [
            {"type": "execute", "stmt": {"sql": sql, "args": [_arg(a) for a in params]}}
        ]
        if is_insert:
            pipeline.append({"type": "execute", "stmt": {"sql": "SELECT last_insert_rowid() AS lid"}})
        results = self._conn.post_pipeline(pipeline)
        first = results[0] if results else {}
        keys, rows = _rows_from_result(first)
        self._rows = [self._conn.row_factory(keys, vals) for vals in rows] if self._conn.row_factory else rows
        self._pos = 0
        self.description = [(k,) for k in keys]
        self.lastrowid = None
        if is_insert and len(results) > 1:
            lid_rows, _ = _rows_from_result(results[1])
            if lid_rows and lid_rows[0]:
                try:
                    self.lastrowid = int(lid_rows[0][0])
                except (TypeError, ValueError):
                    self.lastrowid = None
        if is_insert:
            self._conn.total_changes += 1
        return self

    def _execute_pragma(self, sql: str) -> "TursoCursor":
        m = _re.match(r"(?is)\s*pragma\s+table_info\s*\(\s*([A-Za-z0-9_]+)\s*\)", sql)
        if m:
            table = m.group(1)
            results = self._conn.post_pipeline([
                {"type": "execute", "stmt": {"sql": (
                    "SELECT cid, name, type, [notnull], dflt_value, pk "
                    "FROM pragma_table_info('" + table + "')"
                )}}
            ])
            rows, keys = _rows_from_result(results[0] if results else {})
            self._rows = [self._conn.row_factory(keys, vals) for vals in rows] if self._conn.row_factory else rows
        else:
            self._rows = []
        self._pos = 0
        self.description = None
        self.lastrowid = None
        return self

    def fetchone(self):
        if self._pos >= len(self._rows):
            return None
        row = self._rows[self._pos]
        self._pos += 1
        return row

    def fetchall(self) -> List[Any]:
        rows = self._rows[self._pos:]
        self._pos = len(self._rows)
        return rows

    def fetchmany(self, size: int = 1) -> List[Any]:
        rows = self._rows[self._pos:self._pos + size]
        self._pos += len(rows)
        return rows

    def close(self) -> None:
        self._rows = []


class TursoConnection:
    """sqlite3-like connection over Turso's HTTP pipeline."""

    row_factory = TursoRow

    def __init__(self, url: str, token: str):
        self.url = url
        self.token = token
        self.total_changes = 0

    @classmethod
    def from_env(cls) -> "TursoConnection":
        url = os.environ.get("TURSO_URL", "")
        token = os.environ.get("TURSO_TOKEN", "")
        if not url or not token:
            raise RuntimeError("TURSO_URL and TURSO_TOKEN must be set when BUSINESSNEWS_DB=turso")
        return cls(url=url, token=token)

    def post_pipeline(self, requests: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        import httpx

        host = self.url.split("://", 1)[-1].strip().strip("/")
        endpoint = f"https://{host}/v2/pipeline"
        payload = {"requests": list(requests) + [{"type": "close"}]}
        try:
            resp = httpx.post(
                endpoint,
                json=payload,
                headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
                timeout=60,
            )
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 401:
                raise sqlite3.OperationalError("Turso authentication failed (401)") from exc
            raise sqlite3.OperationalError(f"Turso HTTP {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            raise sqlite3.OperationalError(f"Turso connection error: {exc}") from exc
        out: List[Dict[str, Any]] = []
        for result in resp.json().get("results", []):
            if result.get("type") == "error":
                msg = ((result.get("error") or {}).get("message") or "Turso pipeline error")
                if "constraint failed" in msg.lower():
                    raise sqlite3.IntegrityError(msg)
                raise sqlite3.OperationalError(msg)
            out.append((result.get("response") or {}).get("result") or {})
        return out

    def execute(self, sql: str, params: Iterable[Any] = ()) -> TursoCursor:
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def cursor(self) -> TursoCursor:
        return TursoCursor(self)

    def create_function(self, *args, **kwargs) -> None:  # noqa: ARG002
        """No-op: queries must not rely on user-defined functions on Turso."""

    def commit(self) -> None:
        """No-op: each pipeline request is committed by Turso."""

    def rollback(self) -> None:
        """No-op (documented limitation)."""

    def close(self) -> None:
        return None

    def __enter__(self) -> "TursoConnection":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def _arg(value: Any) -> Dict[str, Any]:
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "integer", "value": str(int(value))}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    return {"type": "text", "value": str(value)}


def _cell(cell: Dict[str, Any]) -> Any:
    ctype = cell.get("type")
    raw = cell.get("value")
    if ctype == "null" or raw is None:
        return None
    if ctype == "integer":
        return int(raw)
    if ctype == "float":
        return float(raw)
    return raw


def _rows_from_result(result: Dict[str, Any]) -> Tuple[List[str], List[List[Any]]]:
    cols = [c.get("name") or "" for c in (result.get("cols") or [])]
    rows = [[_cell(c) for c in row] for row in (result.get("rows") or [])]
    return cols, rows
