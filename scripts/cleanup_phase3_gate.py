"""Bounded one-time cleanup of pre-Phase-3 approved stories.

Deterministic fixes (no model calls):
  * strip publisher/breadcrumb junk from stored summaries
    (text_cleaning.strip_publisher_navigation)
  * upgrade http:// story images to https://

Re-summarization:
  Approved stories whose stored summary fails the 45-68 word QA gate but
  that still have >= 800 chars of stored content are re-summarized through
  the same SummaryRunBudget chain used by ingestion. Only gate-passing
  results are ever written.

DRY-RUN IS THE DEFAULT: without --apply this script writes nothing.
When every LLM provider is quota-exhausted the sample transparently
falls back to the gated extractive summarizer (see the report's
provider mix). The
dry-run still calls the summarizer for a bounded sample
(--resummarize-limit, default 25 newest eligible stories) so the pass
rate, provider mix and per-story cost of a full run can be judged before
any production row is touched.

Usage:
  BUSINESSNEWS_DB=turso TURSO_URL=... TURSO_TOKEN=... [LLM keys...] \
    python scripts/cleanup_phase3_gate.py [--apply] [--resummarize-limit N] \
        [--out phase3_cleanup_report.json]
"""
import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from database import db_connection  # noqa: E402
from llm_summarization import SummaryRunBudget  # noqa: E402
from summarization import upsert_story_summary  # noqa: E402
from text_cleaning import (  # noqa: E402
    strip_breadcrumb_boilerplate,
    strip_publisher_navigation,
    summary_gate_reason,
)

MIN_CONTENT_CHARS = 800


def plan_fixes(summary, image_url):
    """Pure deterministic-fix plan for one stored story.

    Returns a list of (kind, new_value) tuples. A summary fix is only
    planned when stripping junk actually changes the stored text and
    leaves a non-empty summary behind.
    """
    fixes = []
    stored = " ".join(str(summary or "").split())
    cleaned = strip_publisher_navigation(summary or "")
    # Floor at the display threshold (25 words): never replace a stored
    # summary with a shorter stub, and never surface junk-only text.
    if stored and cleaned and cleaned != stored and len(cleaned.split()) >= 25:
        fixes.append(("summary_strip", cleaned))
    image = str(image_url or "")
    if image.lower().startswith("http://"):
        fixes.append(("image_https", "https://" + image[7:]))
    return fixes


def deterministic_scan(conn):
    rows = conn.execute(
        "SELECT id, summary_60, image_url FROM stories "
        "WHERE moderation_status = 'approved' ORDER BY id"
    ).fetchall()
    planned = {"summary_strip": [], "image_https": []}
    breadcrumb_only = 0
    for row in rows:
        summary = row["summary_60"] or ""
        if summary and strip_breadcrumb_boilerplate(summary) != summary.strip():
            breadcrumb_only += 1
        for kind, _value in plan_fixes(summary, row["image_url"]):
            planned[kind].append(row["id"])
    return rows, planned, breadcrumb_only


def apply_deterministic(conn, rows_by_id, planned_ids):
    applied = {"summary_strip": 0, "image_https": 0}
    for story_id in planned_ids["summary_strip"]:
        row = rows_by_id[story_id]
        for kind, value in plan_fixes(row["summary_60"], row["image_url"]):
            if kind == "summary_strip":
                conn.execute(
                    "UPDATE stories SET summary_60 = ?, updated_at = CURRENT_TIMESTAMP "
                    "WHERE id = ? AND moderation_status = 'approved'",
                    (value, story_id),
                )
                applied["summary_strip"] += 1
    for story_id in planned_ids["image_https"]:
        row = rows_by_id[story_id]
        for kind, value in plan_fixes(row["summary_60"], row["image_url"]):
            if kind == "image_https":
                conn.execute(
                    "UPDATE stories SET image_url = ? WHERE id = ? "
                    "AND moderation_status = 'approved'",
                    (value, story_id),
                )
                applied["image_https"] += 1
    conn.commit()
    return applied


def select_resummarize_sample(conn, limit):
    """Newest gate-failing approved stories that still have stored content."""
    rows = conn.execute(
        "SELECT id, headline, summary_60, source_name, source_url, "
        "LENGTH(COALESCE(content, '')) AS content_len, "
        "COALESCE(NULLIF(published_at, ''), created_at) AS sort_date "
        "FROM stories WHERE moderation_status = 'approved' "
        "AND LENGTH(COALESCE(content, '')) >= ? "
        "ORDER BY sort_date DESC, id DESC",
        (MIN_CONTENT_CHARS,),
    ).fetchall()
    eligible = [r for r in rows if summary_gate_reason(r["summary_60"] or "")]
    return eligible, eligible[: max(0, int(limit))]


def resummarize_sample(conn, sample, budget, apply):
    report = {
        "attempted": 0,
        "passed": 0,
        "written": 0,
        "fail_reasons": {},
        "providers": {},
        "samples": [],
    }
    for row in sample:
        content_row = conn.execute(
            "SELECT content FROM stories WHERE id = ?", (row["id"],)
        ).fetchone()
        content = (content_row["content"] if content_row else "") or ""
        summary, meta = budget.summarize(
            row["headline"] or "",
            content,
            row["source_name"] or "",
            row["source_url"] or "",
        )
        report["attempted"] += 1
        provider = str(meta.get("provider") or "unknown")
        report["providers"][provider] = report["providers"].get(provider, 0) + 1
        reason = summary_gate_reason(summary)
        if reason:
            report["fail_reasons"][reason] = report["fail_reasons"].get(reason, 0) + 1
            continue
        report["passed"] += 1
        if len(report["samples"]) < 10:
            report["samples"].append(
                {
                    "story_id": row["id"],
                    "provider": provider,
                    "words_before": len((row["summary_60"] or "").split()),
                    "words_after": len(summary.split()),
                }
            )
        if apply:
            upsert_story_summary(
                conn,
                row["id"],
                summary,
                SimpleNamespace(
                    model_name=meta.get("model_name", ""),
                    model_version=meta.get("model_version", ""),
                ),
            )
            conn.commit()
            report["written"] += 1
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Write fixes (default: dry-run, no writes)")
    parser.add_argument("--resummarize-limit", type=int, default=25)
    parser.add_argument("--out", default="phase3_cleanup_report.json")
    args = parser.parse_args()

    report = {
        "mode": "apply" if args.apply else "dry_run",
        "deterministic": {
            "summary_strip_count": 0,
            "summary_strip_sample_ids": [],
            "breadcrumb_leak_count": 0,
            "image_https_count": 0,
            "image_https_sample_ids": [],
            "applied": {"summary_strip": 0, "image_https": 0},
        },
        "resummarize": {
            "eligible_total": 0,
            "sample_limit": max(0, args.resummarize_limit),
            "attempted": 0,
            "passed": 0,
            "written": 0,
            "fail_reasons": {},
            "providers": {},
            "samples": [],
        },
    }

    with db_connection() as conn:
        rows, planned, breadcrumb_only = deterministic_scan(conn)
        report["deterministic"]["summary_strip_count"] = len(planned["summary_strip"])
        report["deterministic"]["summary_strip_sample_ids"] = planned["summary_strip"][:10]
        report["deterministic"]["breadcrumb_leak_count"] = breadcrumb_only
        report["deterministic"]["image_https_count"] = len(planned["image_https"])
        report["deterministic"]["image_https_sample_ids"] = planned["image_https"][:10]
        if args.apply:
            rows_by_id = {r["id"]: r for r in rows}
            report["deterministic"]["applied"] = apply_deterministic(conn, rows_by_id, planned)

        eligible, sample = select_resummarize_sample(conn, args.resummarize_limit)
        report["resummarize"]["eligible_total"] = len(eligible)
        buckets = {"800_1199": 0, "1200_1999": 0, "2000_3999": 0, "4000_plus": 0}
        for row in eligible:
            length = int(row["content_len"] or 0)
            if length < 1200:
                buckets["800_1199"] += 1
            elif length < 2000:
                buckets["1200_1999"] += 1
            elif length < 4000:
                buckets["2000_3999"] += 1
            else:
                buckets["4000_plus"] += 1
        report["resummarize"]["eligible_content_len_buckets"] = buckets
        budget = SummaryRunBudget()
        report["resummarize"].update(resummarize_sample(conn, sample, budget, args.apply))

    Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"Wrote {args.out} (mode={'apply' if args.apply else 'dry_run'})")


if __name__ == "__main__":
    main()
