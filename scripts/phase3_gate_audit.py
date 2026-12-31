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

    Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
