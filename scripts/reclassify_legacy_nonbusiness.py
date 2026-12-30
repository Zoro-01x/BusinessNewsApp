"""Reclassify out-of-scope legacy stories without deleting their records.

Only the latest bounded sample is touched. Previous moderation statuses are
recorded so the operation can be rolled back exactly.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from business_relevance import business_relevance_reason
from database import db_connection


def reclassify_latest_stories(conn, limit=50):
    safe_limit = max(0, min(50, int(limit)))
    conn.execute(
        """CREATE TABLE IF NOT EXISTS story_relevance_reclassification_backup (
            story_id INTEGER PRIMARY KEY,
            previous_moderation_status TEXT NOT NULL,
            reason TEXT NOT NULL,
            headline TEXT NOT NULL,
            reclassified_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    rows = conn.execute(
        """SELECT id, headline, rss_category_slug, moderation_status
           FROM stories
           ORDER BY COALESCE(NULLIF(published_at, ''), created_at) DESC, id DESC
           LIMIT ?""",
        (safe_limit,),
    ).fetchall()

    changed = []
    for row in rows:
        status = str(row["moderation_status"] or "")
        if status not in {"approved", "pending"}:
            continue
        reason = business_relevance_reason(
            row["headline"],
            {"category_slug": row["rss_category_slug"] or ""},
        )
        if not reason:
            continue
        conn.execute(
            """INSERT OR IGNORE INTO story_relevance_reclassification_backup
               (story_id, previous_moderation_status, reason, headline)
               VALUES (?, ?, ?, ?)""",
            (int(row["id"]), status, reason, str(row["headline"] or "")),
        )
        cursor = conn.execute(
            "UPDATE stories SET moderation_status = 'rejected' WHERE id = ? AND moderation_status = ?",
            (int(row["id"]), status),
        )
        if cursor.rowcount:
            changed.append({
                "id": int(row["id"]),
                "headline": str(row["headline"] or ""),
                "previous_status": status,
                "reason": reason,
            })
    conn.commit()
    return {
        "scanned": len(rows),
        "reclassified": len(changed),
        "stories": changed,
    }


def rollback_reclassification(conn):
    rows = conn.execute(
        """SELECT story_id, previous_moderation_status
           FROM story_relevance_reclassification_backup
           ORDER BY story_id"""
    ).fetchall()
    restored = 0
    for row in rows:
        cursor = conn.execute(
            "UPDATE stories SET moderation_status = ? WHERE id = ? AND moderation_status = 'rejected'",
            (row["previous_moderation_status"], int(row["story_id"])),
        )
        restored += max(0, cursor.rowcount)
    conn.execute("DROP TABLE story_relevance_reclassification_backup")
    conn.commit()
    return {"restored": restored, "backup_rows": len(rows)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args()
    with db_connection() as conn:
        result = reclassify_latest_stories(conn, args.limit)
    print("LEGACY_RELEVANCE_RECLASSIFICATION " + json.dumps(result, sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    main()
