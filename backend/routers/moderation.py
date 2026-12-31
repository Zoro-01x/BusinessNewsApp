"""Summarization and story moderation endpoints."""

from typing import List

from fastapi import APIRouter, HTTPException

from database import db_connection
from ingestion import ensure_story_content
from summarization import get_configured_summarizer, upsert_story_summary, validate_summary_word_count
from text_cleaning import summary_gate_reason

router = APIRouter()


@router.post("/summarize/{story_id}")
async def summarize_story(story_id: int):
    """Generate AI summary for a specific story."""
    with db_connection() as conn:
        row = conn.execute(
            "SELECT headline, content, source_name FROM stories WHERE id = ?",
            (story_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Story not found")

    headline = row["headline"]
    content = (row["content"] or "").strip()
    source_name = row["source_name"] or ""

    # Fetch missing full text outside any active transaction to avoid SQLite locking.
    if not content:
        content = ensure_story_content(story_id).strip()

    summarizer = get_configured_summarizer()
    summary = validate_summary_word_count(
        summarizer.summarize(headline, content, source_name),
        max_words=summarizer.max_words,
    )

    with db_connection() as conn:
        upsert_story_summary(conn, story_id, summary, summarizer)
        conn.commit()

    return {
        "story_id": story_id,
        "summary": summary,
        "word_count": len(summary.split()),
        "saved_to": ["stories.summary_60", "article_summaries.summary"],
    }


@router.post("/summarize-all")
async def summarize_all_pending():
    """Generate summaries for approved stories whose card summary is missing."""
    with db_connection() as conn:
        rows = conn.execute(
            """SELECT s.id, s.headline, s.content, s.source_name
               FROM stories s
               WHERE s.moderation_status = 'approved'
                 AND (s.summary_60 IS NULL OR s.summary_60 = '')
               LIMIT 50"""
        ).fetchall()

    if not rows:
        return {
            "summarized": 0,
            "results": [],
            "saved_to": ["stories.summary_60", "article_summaries.summary"],
            "skipped_existing": True,
        }

    # Fetch missing content before opening a write transaction so ensure_story_content never deadlocks.
    prepared = []
    for row in rows:
        content = (row["content"] or "").strip()
        if not content:
            content = ensure_story_content(row["id"]).strip()
        prepared.append((row["id"], row["headline"], content, row["source_name"] or ""))

    summarizer = get_configured_summarizer()
    results = []
    with db_connection() as conn:
        for story_id, headline, content, source_name in prepared:
            summary = validate_summary_word_count(
                summarizer.summarize(headline, content, source_name),
                max_words=summarizer.max_words,
            )
            upsert_story_summary(conn, story_id, summary, summarizer)
            results.append({
                "story_id": story_id,
                "summary": summary,
                "word_count": len(summary.split()),
            })
        conn.commit()

    return {
        "summarized": len(results),
        "results": results,
        "saved_to": ["stories.summary_60", "article_summaries.summary"],
        "skipped_existing": True,
    }


@router.get("/moderation/pending", response_model=List[dict])
async def get_pending_moderation():
    """Get stories awaiting moderation approval."""
    with db_connection() as conn:
        rows = conn.execute(
            """SELECT s.id, s.headline, s.summary_60, s.source_name, s.created_at,
                      s.moderation_status
               FROM stories s
               WHERE s.moderation_status = 'pending'
               ORDER BY s.created_at DESC"""
        ).fetchall()
    return [dict(row) for row in rows]


def _set_moderation_status(story_id: int, status: str) -> dict:
    with db_connection() as conn:
        cursor = conn.execute(
            "UPDATE stories SET moderation_status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (status, story_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Story not found")
        conn.commit()
    return {"story_id": story_id, "status": status}


@router.post("/moderation/{story_id}/approve")
async def approve_story(story_id: int):
    """Approve a story for publication. Fails closed (409) when the stored
    summary violates the 45-68 word QA gate; regenerate it first."""
    with db_connection() as conn:
        row = conn.execute(
            "SELECT summary_60 FROM stories WHERE id = ?", (story_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Story not found")
    reason = summary_gate_reason(row["summary_60"] or "")
    if reason:
        raise HTTPException(status_code=409, detail=f"summary gate failed: {reason}")
    return _set_moderation_status(story_id, "approved")


@router.post("/moderation/{story_id}/reject")
async def reject_story(story_id: int):
    """Reject a story."""
    return _set_moderation_status(story_id, "rejected")
