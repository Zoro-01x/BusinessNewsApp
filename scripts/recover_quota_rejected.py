"""Recover today's quota-rejected stories back to pending (dry-run default).

Before PR #119, the poller pending-retry counted Workers AI quota
exhaustion toward its two-strike rejection, so healthy stories ingested
during a quota window were permanently rejected minutes after ingestion.
This script finds today's rejected stories that match that exact shape —
business-relevant, non-empty summary, Matchmaker note still pending —
and (with --apply) returns them to pending so the retry pipeline picks
them up again under the fixed quota-deferral rules. Genuine rejections
(non-business, summary-unavailable) are excluded by construction.

Usage:
  BUSINESSNEWS_DB=turso TURSO_URL=... TURSO_TOKEN=... \
    python scripts/recover_quota_rejected.py [--apply] [--since YYYY-MM-DD]
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from business_relevance import business_relevance_reason  # noqa: E402
from database import db_connection  # noqa: E402


def find_recoverable(conn, since):
    rows = conn.execute(
        "SELECT s.id, s.headline, s.rss_category_slug, s.created_at "
        "FROM stories s "
        "JOIN story_index_notes n ON n.story_id = s.id AND n.status = 'pending' "
        "WHERE s.moderation_status = 'rejected' "
        "AND trim(COALESCE(s.summary_60, '')) <> '' "
        "AND s.created_at >= ? "
        "ORDER BY s.id",
        (since + " 00:00:00",),
    ).fetchall()
    recoverable = []
    skipped_non_business = 0
    for row in rows:
        reason = business_relevance_reason(
            row["headline"] or "",
            {"category_slug": row["rss_category_slug"] or ""},
        )
        if reason:
            skipped_non_business += 1
            continue
        recoverable.append(row["id"])
    return recoverable, skipped_non_business


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Write recoveries (default: dry-run)")
    parser.add_argument(
        "--since",
        default=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        help="Recover stories created on/after this UTC date (default: today)",
    )
    parser.add_argument("--out", default="recover_quota_rejected_report.json")
    args = parser.parse_args()

    report = {
        "mode": "apply" if args.apply else "dry_run",
        "since": args.since,
        "recoverable_count": 0,
        "sample_ids": [],
        "skipped_non_business": 0,
        "applied": 0,
    }
    with db_connection() as conn:
        recoverable, skipped = find_recoverable(conn, args.since)
        report["recoverable_count"] = len(recoverable)
        report["sample_ids"] = recoverable[:15]
        report["skipped_non_business"] = skipped
        if args.apply:
            for story_id in recoverable:
                conn.execute(
                    "UPDATE stories SET moderation_status = 'pending' "
                    "WHERE id = ? AND moderation_status = 'rejected'",
                    (story_id,),
                )
            conn.commit()
            report["applied"] = len(recoverable)

    Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"Wrote {args.out} (mode={report['mode']})")


if __name__ == "__main__":
    main()
