"""Reader reports inbox + public story notes (Batch 2).

Public writes (POST /reports, POST /stories/{id}/notes) are exempt from the
admin-token middleware in main.py and are sanitized + rate-limited here.
Owner endpoints (GET /reports, /owner/notes, PATCH/DELETE writes) stay
behind X-Admin-Token == $ADMIN_TOKEN, fail-closed when unset (main.py).
The Pages mirror lives in functions/_lib/direct-turso.js with identical
shapes, limits, and sanitization.
"""

import hashlib
import json
import re
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from database import db_connection

router = APIRouter()

REPORT_MESSAGE_MAX = 1000
NOTE_BODY_MAX = 500
NOTE_NAME_MAX = 40
RATE_LIMIT_PER_MINUTE = 5

_TAG_RE = re.compile(r"<[^>]+>")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_SCHEMA_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        message TEXT NOT NULL,
        url TEXT DEFAULT '',
        story_id INTEGER,
        context_json TEXT DEFAULT '{}',
        ip_hash TEXT DEFAULT '',
        status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS story_public_notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        story_id INTEGER NOT NULL,
        display_name TEXT NOT NULL DEFAULT 'Reader',
        body TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'visible' CHECK (status IN ('visible', 'hidden')),
        ip_hash TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (story_id) REFERENCES stories(id)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_public_notes_story ON story_public_notes(story_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_reports_status_created ON reports(status, created_at DESC)",
)


def ensure_reader_tables(conn):
    for statement in _SCHEMA_STATEMENTS:
        conn.execute(statement)


def sanitize_text(value, max_chars):
    """Strip tags/control chars, collapse whitespace, cap length."""
    text = _TAG_RE.sub(" ", str(value or ""))
    text = _CTRL_RE.sub(" ", text)
    text = " ".join(text.split())
    return text[:max_chars].strip()


def display_name_or_default(value):
    name = sanitize_text(value, NOTE_NAME_MAX)
    return name or "Reader"


def _client_ip(request):
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


def _ip_hash(request):
    ip = _client_ip(request)
    if not ip:
        return ""
    return hashlib.sha256(ip.encode("utf-8", "ignore")).hexdigest()[:16]


def _rate_limited(conn, table, ip_hash):
    if not ip_hash:
        return False
    row = conn.execute(
        f"SELECT COUNT(*) AS c FROM {table} WHERE ip_hash = ? "
        "AND created_at >= datetime('now', '-60 seconds')",
        (ip_hash,),
    ).fetchone()
    return bool(row and int(row["c"]) >= RATE_LIMIT_PER_MINUTE)


def _approved_story(conn, story_id):
    return conn.execute(
        "SELECT id FROM stories WHERE id = ? AND moderation_status = 'approved'",
        (int(story_id),),
    ).fetchone()


def _sanitize_context(raw):
    raw = raw if isinstance(raw, dict) else {}
    clean = {}
    for key in ("viewport", "theme", "feedView", "language", "path"):
        value = sanitize_text(raw.get(key), 60)
        if value:
            clean[key] = value
    user_agent = sanitize_text(raw.get("userAgent"), 200)
    if user_agent:
        clean["userAgent"] = user_agent
    return clean


class ReportCreate(BaseModel):
    message: str = ""
    url: str = ""
    storyId: Optional[int] = None
    context: Optional[dict] = None


class NoteCreate(BaseModel):
    body: str = ""
    display_name: str = ""


class StatusUpdate(BaseModel):
    status: str = ""


@router.post("/reports", status_code=201)
async def create_report(body: ReportCreate, request: Request):
    message = sanitize_text(body.message, REPORT_MESSAGE_MAX)
    if not message:
        raise HTTPException(status_code=422, detail="Report message is required")
    context = _sanitize_context(body.context)
    ip_hash = _ip_hash(request)
    with db_connection() as conn:
        ensure_reader_tables(conn)
        if _rate_limited(conn, "reports", ip_hash):
            raise HTTPException(status_code=429, detail="Too many reports, please wait a minute")
        cursor = conn.execute(
            "INSERT INTO reports (message, url, story_id, context_json, ip_hash) VALUES (?, ?, ?, ?, ?)",
            (
                message,
                sanitize_text(body.url, 500),
                body.storyId,
                json.dumps(context, ensure_ascii=False)[:2000],
                ip_hash,
            ),
        )
        conn.commit()
        report_id = cursor.lastrowid
    return {"id": report_id, "status": "open"}


@router.get("/reports")
async def list_reports(status_filter: Optional[str] = Query(default=None, alias="status")):
    with db_connection() as conn:
        ensure_reader_tables(conn)
        if status_filter in ("open", "resolved"):
            rows = conn.execute(
                "SELECT * FROM reports WHERE status = ? ORDER BY created_at DESC, id DESC LIMIT 100",
                (status_filter,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM reports ORDER BY created_at DESC, id DESC LIMIT 100"
            ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        try:
            item["context"] = json.loads(item.pop("context_json") or "{}")
        except (TypeError, ValueError):
            item["context"] = {}
        item.pop("ip_hash", None)
        out.append(item)
    return out


@router.patch("/reports/{report_id}")
async def update_report(report_id: int, body: StatusUpdate):
    if body.status not in ("open", "resolved"):
        raise HTTPException(status_code=422, detail="Status must be open or resolved")
    with db_connection() as conn:
        ensure_reader_tables(conn)
        cursor = conn.execute(
            "UPDATE reports SET status = ? WHERE id = ?", (body.status, int(report_id))
        )
        conn.commit()
        if not cursor.rowcount:
            raise HTTPException(status_code=404, detail="Report not found")
        row = conn.execute("SELECT * FROM reports WHERE id = ?", (int(report_id),)).fetchone()
    item = dict(row)
    try:
        item["context"] = json.loads(item.pop("context_json") or "{}")
    except (TypeError, ValueError):
        item["context"] = {}
    item.pop("ip_hash", None)
    return item


@router.get("/stories/{story_id}/notes")
async def list_public_notes(story_id: int):
    with db_connection() as conn:
        ensure_reader_tables(conn)
        if not _approved_story(conn, story_id):
            raise HTTPException(status_code=404, detail="Story not found")
        rows = conn.execute(
            """SELECT id, story_id, display_name, body, created_at
               FROM story_public_notes
               WHERE story_id = ? AND status = 'visible'
               ORDER BY created_at DESC, id DESC LIMIT 50""",
            (int(story_id),),
        ).fetchall()
    return [dict(row) for row in rows]


@router.post("/stories/{story_id}/notes", status_code=201)
async def create_public_note(story_id: int, body: NoteCreate, request: Request):
    text = sanitize_text(body.body, NOTE_BODY_MAX)
    if not text:
        raise HTTPException(status_code=422, detail="Note text is required")
    ip_hash = _ip_hash(request)
    with db_connection() as conn:
        ensure_reader_tables(conn)
        if not _approved_story(conn, story_id):
            raise HTTPException(status_code=404, detail="Story not found")
        if _rate_limited(conn, "story_public_notes", ip_hash):
            raise HTTPException(status_code=429, detail="Too many notes, please wait a minute")
        cursor = conn.execute(
            "INSERT INTO story_public_notes (story_id, display_name, body, ip_hash) VALUES (?, ?, ?, ?)",
            (int(story_id), display_name_or_default(body.display_name), text, ip_hash),
        )
        conn.commit()
        note_id = cursor.lastrowid
        row = conn.execute(
            "SELECT id, story_id, display_name, body, created_at FROM story_public_notes WHERE id = ?",
            (note_id,),
        ).fetchone()
    return dict(row)


@router.get("/owner/notes")
async def list_owner_notes():
    with db_connection() as conn:
        ensure_reader_tables(conn)
        rows = conn.execute(
            """SELECT n.id, n.story_id, s.headline, n.display_name, n.body, n.status, n.created_at
               FROM story_public_notes n
               LEFT JOIN stories s ON s.id = n.story_id
               ORDER BY n.created_at DESC, n.id DESC LIMIT 100"""
        ).fetchall()
    return [dict(row) for row in rows]


@router.patch("/notes/{note_id}")
async def update_note(note_id: int, body: StatusUpdate):
    if body.status not in ("visible", "hidden"):
        raise HTTPException(status_code=422, detail="Status must be visible or hidden")
    with db_connection() as conn:
        ensure_reader_tables(conn)
        cursor = conn.execute(
            "UPDATE story_public_notes SET status = ? WHERE id = ?", (body.status, int(note_id))
        )
        conn.commit()
        if not cursor.rowcount:
            raise HTTPException(status_code=404, detail="Note not found")
    return {"id": int(note_id), "status": body.status}


@router.delete("/notes/{note_id}")
async def delete_note(note_id: int):
    with db_connection() as conn:
        ensure_reader_tables(conn)
        cursor = conn.execute("DELETE FROM story_public_notes WHERE id = ?", (int(note_id),))
        conn.commit()
        if not cursor.rowcount:
            raise HTTPException(status_code=404, detail="Note not found")
    return {"deleted": int(note_id)}
