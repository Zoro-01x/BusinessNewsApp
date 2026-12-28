"""Measure metadata-only Relevant News against the retained 15-day production pool.

Input is the JSON response body from GET /stories?limit=500&offset=N&date_from=...&date_to=...
No article content, database export, provider calls, or source-body fields are required.
"""
import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from reel_patterns import relevant_link_rejection_reason, score_relevant_link

SAMPLE_IDS = {
    24195, 24189, 24149, 24150, 24152, 24174, 24107, 24083, 23970, 23975,
    23966, 23932, 23919, 23905, 23888, 23891, 23894, 23871, 23873, 23836,
}


def parse_time(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def story_time(row):
    return parse_time(row.get("published_at") or row.get("created_at"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="Saved paginated production GET /stories JSON")
    parser.add_argument("--output", help="Optional JSON report path")
    parser.add_argument("--as-of", help="UTC ISO timestamp for reproducible 15-day cutoff")
    parser.add_argument("--window-days", type=int, default=15)
    args = parser.parse_args()

    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    rows = payload.get("stories", payload) if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise SystemExit("Expected a JSON array or an object containing a stories array")
    as_of = parse_time(args.as_of) if args.as_of else datetime.now(timezone.utc)
    cutoff = as_of - timedelta(days=args.window_days)
    rows = [
        row for row in rows
        if isinstance(row, dict) and row.get("id") is not None
        and story_time(row) and cutoff <= story_time(row) <= as_of
    ]
    by_id = {int(row["id"]): row for row in rows}
    missing = sorted(SAMPLE_IDS - set(by_id))
    if missing:
        raise SystemExit(
            "Production response is missing sample IDs inside the requested retention window: "
            + ", ".join(map(str, missing))
        )

    candidates = [row for row in rows if int(row["id"]) not in SAMPLE_IDS]
    report = []
    for story_id in sorted(SAMPLE_IDS):
        current = by_id[story_id]
        links = []
        rejection_counts = {}
        for candidate in candidates:
            link = score_relevant_link(current, candidate)
            if link:
                links.append({
                    "candidate_id": int(candidate["id"]),
                    "candidate_headline": candidate.get("headline", ""),
                    "candidate_published_at": candidate.get("published_at") or candidate.get("created_at"),
                    "direction": link["direction"],
                    "link_type": link["link_type"],
                    "shared_entity": link["shared_entity"],
                    "shared_numbers": link["shared_numbers"],
                    "same_category": link["same_category"],
                    "same_subcategory": link["same_subcategory"],
                    "chronology": link["chronology"],
                    "evidence": link["evidence"],
                    "why_direction": link["curiosity_reason"],
                    "score": link["score"],
                })
            else:
                reason = relevant_link_rejection_reason(current, candidate)
                rejection_counts[reason] = rejection_counts.get(reason, 0) + 1
        links.sort(key=lambda item: (item["score"], item["candidate_published_at"]), reverse=True)
        report.append({
            "story_id": story_id,
            "headline": current.get("headline", ""),
            "candidate_pool_size": len(candidates),
            "upstream": [link for link in links if link["direction"] == "upstream"],
            "downstream": [link for link in links if link["direction"] == "downstream"],
            "link_count": len(links),
            "rejection_counts": rejection_counts,
        })

    counts = [item["link_count"] for item in report]
    covered = sum(count >= 3 for count in counts)
    examples = sorted(
        (item for item in report if item["link_count"]),
        key=lambda item: item["link_count"],
        reverse=True,
    )[:5]
    result = {
        "window_days": args.window_days,
        "window_start_utc": cutoff.isoformat(),
        "window_end_utc": as_of.isoformat(),
        "pool_story_count": len(rows),
        "candidate_count_excluding_sample": len(candidates),
        "sample_count": len(report),
        "stories_with_at_least_3_links": covered,
        "coverage_percent": round(covered / len(report) * 100, 2),
        "median_links_per_story": statistics.median(counts) if counts else 0,
        "five_example_chains": examples,
        "stories": report,
    }
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
