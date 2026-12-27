"""Measure PR57 Relevant News against a full exported 30-day candidate pool.

Input JSON may be a list of story rows or {"stories": [...]}.
Required fields: id, published_at, headline, summary_60, rss_category_slug,
rss_subcategory_slug. content, tags and impact_tags improve evidence matching.
No network or database calls are made by this script.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="Full production DB snapshot export JSON")
    parser.add_argument("--output", help="Optional JSON report path")
    args = parser.parse_args()
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    rows = payload.get("stories", payload) if isinstance(payload, dict) else payload
    by_id = {int(row["id"]): row for row in rows if row.get("id") is not None}
    missing = sorted(SAMPLE_IDS - set(by_id))
    if missing:
        raise SystemExit("Export missing sample story IDs: " + ", ".join(map(str, missing)))
    candidates = [row for row in rows if int(row["id"]) not in SAMPLE_IDS]
    report = []
    for story_id in sorted(SAMPLE_IDS):
        current = by_id[story_id]
        current_time = parse_time(current.get("published_at") or current.get("created_at"))
        links = []
        candidate_count = 0
        if current_time:
            for candidate in candidates:
                candidate_time = parse_time(candidate.get("published_at") or candidate.get("created_at"))
                if not candidate_time or abs((candidate_time - current_time).total_seconds()) > 30 * 86400:
                    continue
                candidate_count += 1
                if relevant_link_rejection_reason(current, candidate) is not None:
                    continue
                link = score_relevant_link(current, candidate)
                if link:
                    links.append({
                        "candidate_id": int(candidate["id"]),
                        "direction": link["direction"],
                        "link_type": link["link_type"],
                        "evidence_terms": link["evidence_terms"],
                        "evidence": link["evidence"],
                    })
        report.append({
            "story_id": story_id,
            "candidate_pool_size": candidate_count,
            "upstream": [link for link in links if link["direction"] == "upstream"],
            "downstream": [link for link in links if link["direction"] == "downstream"],
            "link_count": len(links),
        })
    covered = sum(item["link_count"] >= 3 for item in report)
    result = {
        "sample_count": len(report),
        "candidate_pool_size": len(candidates),
        "stories_with_at_least_3_links": covered,
        "coverage_percent": round(covered / len(report) * 100, 2),
        "stories": report,
    }
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
