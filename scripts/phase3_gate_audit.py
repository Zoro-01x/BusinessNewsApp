"""Read-only audit: how many stored approved stories fail the Phase 3 gate.

The 45-68 word QA gate (text_cleaning.summary_gate_reason) applies at
ingestion time going forward. This script measures the existing Turso
catalogue against the same rules so a one-time cleanup can be sized:
word-count buckets, defect reasons, breadcrumb leaks, http:// images,
and how many failing stories still have stored content to re-summarize
from. It never writes to the database.

Usage (against Turso):
  BUSINESSNEWS_DB=turso TURSO_URL=... TURSO_TOKEN=... \
    python scripts/phase3_gate_audit.py [--out phase3_gate_audit.json]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from database import db_connection  # noqa: E402
from text_cleaning import (  # noqa: E402
    strip_breadcrumb_boilerplate,
    summary_gate_reason,
)


def word_bucket(count):
    if count == 0:
        return "empty"
    if count < 25:
        return "under_25_hidden_by_pages_hydrate"
    if count < 45:
        return "25_to_44"
    if count <= 68:
        return "45_to_68_pass"
    return "over_68"




def recent_health(conn, hours=48):
    """Guardrail over stories approved inside the recent window: gate
    failures, breadcrumb leaks and http images must stay at zero, and
    Matchmaker coverage (complete index notes) must stay high. Also
    surfaces the pending-with-summary backlog stranded awaiting indexing.
    """
    window = f"-{int(hours)} hours"
    rows = conn.execute(
        "SELECT id, summary_60, image_url FROM stories "
        "WHERE moderation_status = 'approved' AND created_at >= datetime('now', ?)",
        (window,),
    ).fetchall()
    health = {
        "window_hours": int(hours),
        "approved": len(rows),
        "gate_reasons": {},
        "below_gate": 0,
        "breadcrumb_leaks": 0,
        "http_images": 0,
        "matchmaker": {
            "complete": 0,
            "complete_zero_connections": 0,
            "without_note": 0,
            "complete_pct": 0.0,
        },
        "pending_with_summary_backlog": 0,
        "pending_oldest_created_at": None,
        "breached": False,
        "breach_reasons": [],
    }
    for row in rows:
        summary = row["summary_60"] or ""
        reason = summary_gate_reason(summary)
        if reason:
            health["gate_reasons"][reason] = health["gate_reasons"].get(reason, 0) + 1
            health["below_gate"] += 1
        if summary and strip_breadcrumb_boilerplate(summary) != summary.strip():
            health["breadcrumb_leaks"] += 1
        if str(row["image_url"] or "").lower().startswith("http://"):
            health["http_images"] += 1

    cov = conn.execute(
        "SELECT COUNT(*) AS total, "
        "COALESCE(SUM(CASE WHEN n.story_id IS NOT NULL AND n.status = 'complete' THEN 1 ELSE 0 END), 0) AS complete, "
        "COALESCE(SUM(CASE WHEN n.story_id IS NULL THEN 1 ELSE 0 END), 0) AS without_note "
        "FROM stories s LEFT JOIN story_index_notes n ON n.story_id = s.id "
        "WHERE s.moderation_status = 'approved' AND s.created_at >= datetime('now', ?)",
        (window,),
    ).fetchone()
    total = int(cov["total"] or 0)
    complete = int(cov["complete"] or 0)
    health["matchmaker"]["complete"] = complete
    health["matchmaker"]["without_note"] = int(cov["without_note"] or 0)
    health["matchmaker"]["complete_pct"] = round(100.0 * complete / total, 1) if total else 0.0
    health["matchmaker"]["complete_zero_connections"] = int(
        conn.execute(
            "SELECT COUNT(*) AS n FROM stories s "
            "JOIN story_index_notes n ON n.story_id = s.id AND n.status = 'complete' "
            "WHERE s.moderation_status = 'approved' AND s.created_at >= datetime('now', ?) "
            "AND NOT EXISTS (SELECT 1 FROM story_connections c "
            "WHERE c.from_story_id = s.id OR c.to_story_id = s.id)",
            (window,),
        ).fetchone()["n"]
        or 0
    )

    backlog = conn.execute(
        "SELECT COUNT(*) AS n, MIN(created_at) AS oldest FROM stories "
        "WHERE moderation_status = 'pending' AND trim(COALESCE(summary_60, '')) <> ''"
    ).fetchone()
    health["pending_with_summary_backlog"] = int(backlog["n"] or 0)
    health["pending_oldest_created_at"] = backlog["oldest"]

    reasons = []
    if health["breadcrumb_leaks"]:
        reasons.append("breadcrumb_leaks>0")
    if health["http_images"]:
        reasons.append("http_images>0")
    if total and health["below_gate"] / total > 0.05:
        reasons.append("below_gate_rate>5%")
    if total and complete / total < 0.8:
        reasons.append("matchmaker_complete_rate<80%")
    if health["pending_with_summary_backlog"] > 50:
        reasons.append("pending_backlog>50")
    health["breached"] = bool(reasons)
    health["breach_reasons"] = reasons
    return health

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="phase3_gate_audit.json")
    args = parser.parse_args()

    report = {
        "total_approved": 0,
        "word_buckets": {},
        "gate_reasons": {},
        "breadcrumb_leaks": 0,
        "breadcrumb_leak_sample_ids": [],
        "http_images": 0,
        "failing_with_stored_content": 0,
        "failing_without_content": 0,
        "failing_sample_ids": [],
        "over_68_sample_ids": [],
    }

    with db_connection() as conn:
        rows = conn.execute(
            "SELECT id, headline, summary_60, image_url, LENGTH(content) AS content_len "
            "FROM stories WHERE moderation_status = 'approved' ORDER BY id"
        ).fetchall()
        health = recent_health(conn)

    for row in rows:
        report["total_approved"] += 1
        summary = row["summary_60"] or ""
        words = len(summary.split()) if summary.strip() else 0
        bucket = word_bucket(words)
        report["word_buckets"][bucket] = report["word_buckets"].get(bucket, 0) + 1

        reason = summary_gate_reason(summary)
        if reason:
            report["gate_reasons"][reason] = report["gate_reasons"].get(reason, 0) + 1
            if (row["content_len"] or 0) >= 800:
                report["failing_with_stored_content"] += 1
            else:
                report["failing_without_content"] += 1
            if len(report["failing_sample_ids"]) < 15:
                report["failing_sample_ids"].append(row["id"])

        if reason == "word_count_over" and len(report["over_68_sample_ids"]) < 15:
            report["over_68_sample_ids"].append(row["id"])

        if summary and strip_breadcrumb_boilerplate(summary) != summary.strip():
            report["breadcrumb_leaks"] += 1
            if len(report["breadcrumb_leak_sample_ids"]) < 15:
                report["breadcrumb_leak_sample_ids"].append(row["id"])

        if str(row["image_url"] or "").lower().startswith("http://"):
            report["http_images"] += 1

    report["recent_health"] = health
    report["breached"] = health["breached"]
    Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
