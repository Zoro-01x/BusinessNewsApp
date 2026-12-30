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
from summarization import clean_summary_text


def reclassify_latest_stories(conn, limit=50):
    safe_limit = max(0, min(50, int(limit)))
    conn.execute(
        """CREATE TABLE IF NOT EXISTS story_relevance_reclassification_backup (
            story_id INTEGER PRIMARY KEY,
            previous_moderation_status TEXT NOT NULL,
            reason TEXT NOT NULL,
            headline TEXT NOT NULL,
            previous_summary_60 TEXT,
            summary_changed INTEGER NOT NULL DEFAULT 0,
            previous_rss_category_slug TEXT,
            category_changed INTEGER NOT NULL DEFAULT 0,
            previous_category_id INTEGER,
            category_id_changed INTEGER NOT NULL DEFAULT 0,
            reclassified_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    business_category_id = None
    try:
        category_row = conn.execute(
            "SELECT id FROM categories WHERE slug = 'business-economy' LIMIT 1"
        ).fetchone()
        business_category_id = int(category_row["id"]) if category_row else None
    except Exception:
        business_category_id = None

    rows = conn.execute(
        """SELECT id, headline, rss_category_slug, category_id, moderation_status, summary_60, author
           FROM stories
           ORDER BY COALESCE(NULLIF(published_at, ''), created_at) DESC, id DESC
           LIMIT ?""",
        (safe_limit,),
    ).fetchall()

    changed = []
    summaries_cleaned = 0
    for row in rows:
        status = str(row["moderation_status"] or "")
        if status not in {"approved", "pending"}:
            continue
        reason = business_relevance_reason(
            row["headline"],
            {"category_slug": row["rss_category_slug"] or ""},
        )
        previous_summary = str(row["summary_60"] or "")
        cleaned_summary = clean_summary_text(
            previous_summary,
            author=str(row["author"] or ""),
            headline=str(row["headline"] or ""),
        )
        summary_changed = cleaned_summary != previous_summary
        previous_category = str(row["rss_category_slug"] or "")
        previous_category_id = row["category_id"]
        api_categories = {"business-economy", "markets-finance", "technology", "india-national", "world-international"}
        category_changed = not reason and previous_category not in api_categories
        category_id_changed = bool(category_changed and business_category_id is not None and previous_category_id != business_category_id)
        if not reason and not summary_changed and not category_changed:
            continue
        backup_reason = reason or ("category_reclassified_for_api" if category_changed else "summary_cleaned_only")
        conn.execute(
            """INSERT OR IGNORE INTO story_relevance_reclassification_backup
               (story_id, previous_moderation_status, reason, headline,
                previous_summary_60, summary_changed, previous_rss_category_slug, category_changed,
                previous_category_id, category_id_changed)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                int(row["id"]), status, backup_reason, str(row["headline"] or ""),
                previous_summary if summary_changed else None, 1 if summary_changed else 0,
                previous_category if category_changed else None, 1 if category_changed else 0,
                previous_category_id if category_id_changed else None, 1 if category_id_changed else 0,
            ),
        )
        status_changed = bool(reason)
        if status_changed:
            conn.execute(
                "UPDATE stories SET moderation_status = 'rejected' WHERE id = ? AND moderation_status = ?",
                (int(row["id"]), status),
            )
        if summary_changed:
            conn.execute(
                "UPDATE stories SET summary_60 = ? WHERE id = ?",
                (cleaned_summary, int(row["id"])),
            )
            summaries_cleaned += 1
        if category_changed:
            conn.execute(
                "UPDATE stories SET rss_category_slug = 'business-economy', category_id = COALESCE(?, category_id) WHERE id = ?",
                (business_category_id, int(row["id"])),
            )
        changed.append({
            "id": int(row["id"]),
            "headline": str(row["headline"] or ""),
            "previous_status": status,
            "reason": reason,
            "summary_cleaned": summary_changed,
            "category_reclassified": category_changed,
            "category_id_reclassified": category_id_changed,
        })
    conn.commit()
    return {
        "scanned": len(rows),
        "reclassified": sum(1 for item in changed if item["reason"]),
        "summaries_cleaned": summaries_cleaned,
        "categories_reclassified": sum(1 for item in changed if item["category_reclassified"]),
        "changed": len(changed),
        "stories": changed,
    }


def rollback_reclassification(conn):
    rows = conn.execute(
        """SELECT story_id, previous_moderation_status, previous_summary_60, summary_changed,
                  previous_rss_category_slug, category_changed, previous_category_id, category_id_changed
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
        if int(row["summary_changed"] or 0):
            conn.execute(
                "UPDATE stories SET summary_60 = ? WHERE id = ?",
                (row["previous_summary_60"], int(row["story_id"])),
            )
        if int(row["category_changed"] or 0):
            conn.execute(
                "UPDATE stories SET rss_category_slug = ? WHERE id = ?",
                (row["previous_rss_category_slug"], int(row["story_id"])),
            )
        if int(row["category_id_changed"] or 0):
            conn.execute(
                "UPDATE stories SET category_id = ? WHERE id = ?",
                (row["previous_category_id"], int(row["story_id"])),
            )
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
