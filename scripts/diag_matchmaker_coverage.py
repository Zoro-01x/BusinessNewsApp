"""Read-only diagnostic: why do recent approved stories lack index notes?"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from database import db_connection  # noqa: E402


def main():
    out = {}
    with db_connection() as conn:
        out["notes_total"] = conn.execute(
            "SELECT COUNT(*) AS n FROM story_index_notes"
        ).fetchone()["n"]
        out["notes_by_status"] = {
            r["status"]: r["n"]
            for r in conn.execute(
                "SELECT status, COUNT(*) AS n FROM story_index_notes GROUP BY status"
            ).fetchall()
        }
        out["approved48_hasnote_x_empty"] = [
            dict(r)
            for r in conn.execute(
                "SELECT CASE WHEN n.story_id IS NULL THEN 'no_note' ELSE n.status END AS note_state, "
                "CASE WHEN trim(COALESCE(s.summary_60,'')) = '' THEN 'empty' ELSE 'has_summary' END AS summary_state, "
                "COUNT(*) AS n "
                "FROM stories s LEFT JOIN story_index_notes n ON n.story_id = s.id "
                "WHERE s.moderation_status = 'approved' AND s.created_at >= datetime('now', '-48 hours') "
                "GROUP BY note_state, summary_state ORDER BY n DESC"
            ).fetchall()
        ]
        out["pending48_by_note"] = [
            dict(r)
            for r in conn.execute(
                "SELECT CASE WHEN n.story_id IS NULL THEN 'no_note' ELSE n.status END AS note_state, "
                "COUNT(*) AS n "
                "FROM stories s LEFT JOIN story_index_notes n ON n.story_id = s.id "
                "WHERE s.moderation_status = 'pending' AND s.created_at >= datetime('now', '-48 hours') "
                "GROUP BY note_state ORDER BY n DESC"
            ).fetchall()
        ]
        out["approved_by_day_7d"] = [
            dict(r)
            for r in conn.execute(
                "SELECT date(created_at) AS day, COUNT(*) AS n FROM stories "
                "WHERE moderation_status = 'approved' AND created_at >= datetime('now', '-7 days') "
                "GROUP BY day ORDER BY day"
            ).fetchall()
        ]
        out["notes_created_by_day_7d"] = [
            dict(r)
            for r in conn.execute(
                "SELECT date(created_at) AS day, COUNT(*) AS n FROM story_index_notes "
                "WHERE created_at >= datetime('now', '-7 days') GROUP BY day ORDER BY day"
            ).fetchall()
        ]
        out["notes_completed_by_day_7d"] = [
            dict(r)
            for r in conn.execute(
                "SELECT date(updated_at) AS day, COUNT(*) AS n FROM story_index_notes "
                "WHERE status = 'complete' AND updated_at >= datetime('now', '-7 days') "
                "GROUP BY day ORDER BY day"
            ).fetchall()
        ]
        out["noteless_recent_sample"] = [
            dict(r)
            for r in conn.execute(
                "SELECT s.id, s.created_at, s.published_at, s.source_name, "
                "s.rss_category_slug, LENGTH(COALESCE(s.summary_60,'')) AS summary_len, s.updated_at "
                "FROM stories s LEFT JOIN story_index_notes n ON n.story_id = s.id "
                "WHERE s.moderation_status = 'approved' AND n.story_id IS NULL "
                "AND s.created_at >= datetime('now', '-48 hours') ORDER BY s.id DESC LIMIT 8"
            ).fetchall()
        ]
        out["latest_ids_check"] = [
            dict(r)
            for r in conn.execute(
                "SELECT s.id, s.moderation_status, s.created_at, "
                "LENGTH(COALESCE(s.summary_60,'')) AS summary_len, n.status AS note_status "
                "FROM stories s LEFT JOIN story_index_notes n ON n.story_id = s.id "
                "WHERE s.id >= 26425 ORDER BY s.id DESC LIMIT 15"
            ).fetchall()
        ]
    print(json.dumps(out, indent=2, default=str))
    Path("diag_matchmaker_coverage.json").write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
