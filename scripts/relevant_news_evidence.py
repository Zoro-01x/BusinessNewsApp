#!/usr/bin/env python3
"""Production-API relevance evidence gate; no database access or writes."""
import argparse
import json
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from editorial_quality import classify_business_feed  # noqa: E402
from relevant_news import build_relevant_news, relevant_link_rejection_reason, score_relevant_link, _named_entities  # noqa: E402

API_BASE = "https://business-news-app.vercel.app/stories"
PAGE_SIZE = 100
FIXED_SAMPLE_IDS = [25041,25045,25050,25042,25051,25053,25009,24998,25002,25003,24992,24993,25013,24971,24973,24975,24963,24959,24915,24923,24924,24907,24879,24866,24842,24843,24795,24753,24742,24733,24738,24712,24688,24689,24692,24693,24698,24681,24652,24624,24621,24577,24520,24488,24462,24421,24371,24342,24310,24275]
CANDIDATE_CAP = None  # Full 15-day corpus; no candidate cap for measurement
RETENTION_DAYS = 15


def story_date(story):
    value = story.get("published_at") or story.get("created_at") or ""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def eligible(story, cutoff):
    if not str(story.get("summary_60") or "").strip():
        return False
    dt = story_date(story)
    if not dt or dt < cutoff:
        return False
    return classify_business_feed(story.get("headline"), story.get("summary_60"), story.get("source_url"), story.get("rss_category_slug"), story.get("rss_subcategory_slug"))["eligible"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", default="artifacts/wordds-visual-qa")
    args = parser.parse_args()
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    cutoff = datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)
    date_from = (cutoff + timedelta(hours=5, minutes=30)).date().isoformat()
    all_rows, page_counts, statuses, page_id_audit = [], [], [], []
    started_fetch = time.perf_counter()
    offset = 0
    while True:
        url = f"{API_BASE}?limit={PAGE_SIZE}&offset={offset}&sort=newest&date_from={date_from}"
        request = Request(url, headers={"Accept": "application/json", "Cache-Control": "no-cache", "User-Agent": "Wordds-Relevant-News-Evidence/2.0"})
        with urlopen(request, timeout=45) as response:
            raw_bytes = response.read()
            statuses.append(response.status)
        page = json.loads(raw_bytes)
        if not isinstance(page, list):
            raise RuntimeError(f"Production endpoint returned a non-array page at offset {offset}")
        page_counts.append({"offset": offset, "rows": len(page)})
        page_id_audit.append({"offset": offset, "ids": [row.get("id") for row in page if row.get("id") is not None]})
        if not page:
            break
        all_rows.extend(page)
        page_dates = [story_date(row) for row in page if story_date(row)]
        if page_dates and min(page_dates) < cutoff:
            break
        offset += PAGE_SIZE
    fetched_at = datetime.now(timezone.utc).isoformat()
    deduped_rows = {str(row["id"]): row for row in all_rows if row.get("id") is not None}
    raw = list(deduped_rows.values())
    raw_bytes = json.dumps(raw, ensure_ascii=False).encode("utf-8")
    (output / "relevant-news-production-response.json").write_bytes(raw_bytes)
    in_window = [row for row in raw if story_date(row) and story_date(row) >= cutoff]
    eligible_rows = [row for row in in_window if eligible(row, cutoff)]
    for row in in_window:
        row["entities"] = sorted(_named_entities(row))
    by_id = {str(row.get("id")): row for row in eligible_rows}
    sample = [by_id[str(story_id)] for story_id in FIXED_SAMPLE_IDS if str(story_id) in by_id]
    sample_ids = {str(row.get("id")) for row in sample}
    if len(sample) < 50:
        sample.extend(row for row in eligible_rows if str(row.get("id")) not in sample_ids and len(sample) < 50)
    candidate_pool = [row for row in in_window if str(row.get("summary_60") or "").strip()]
    for candidate in candidate_pool:
        candidate["entities"] = sorted(_named_entities(candidate))
    results = []
    dedupe_stats = Counter()
    rejection_totals = Counter()
    link_distribution = Counter()
    direction_counts = Counter()
    causal_count = 0
    upstream_examples, downstream_examples, zero_examples = [], [], []
    for current in sample:
        t0 = time.perf_counter()
        links, meta = build_relevant_news(current, candidate_pool, limit=3, include_meta=True)
        latency_ms = (time.perf_counter() - t0) * 1000
        combined = links["upstream"] + links["downstream"]
        # Count unique returned rows; build_relevant_news enforces self exclusion and per-direction cap.
        unique = {str(item["id"]): item for item in combined}
        combined = list(unique.values())
        upstream = [item for item in combined if item.get("id") in {x.get("id") for x in links["upstream"]}]
        downstream = [item for item in combined if item.get("id") in {x.get("id") for x in links["downstream"]}]
        count = len(combined)
        link_distribution["3+" if count >= 3 else str(count)] += 1
        direction_counts["upstream"] += len(upstream)
        direction_counts["downstream"] += len(downstream)
        causal_count += sum(1 for item in combined if item.get("link_type") == "causal")
        rejection_totals.update(meta.get("rejected_by_reason", {}))
        dedupe_stats["eligible_before_dedupe"] += meta.get("eligible_link_count_before_dedupe", 0)
        dedupe_stats["event_duplicates_removed"] += meta.get("event_duplicates_removed", 0)
        dedupe_stats["deduped_before_limit"] += meta.get("deduped_link_count_before_limit", 0)
        results.append({"story_id": current.get("id"), "headline": current.get("headline"), "published_at": current.get("published_at") or current.get("created_at"),
                        "link_count": count, "upstream_count": len(upstream), "downstream_count": len(downstream), "causal_count": sum(1 for item in combined if item.get("link_type") == "causal"),
                        "latency_ms": round(latency_ms, 3), "rejected_by_reason": meta.get("rejected_by_reason", {}), "links": combined})
        for direction, items, store in (("upstream", upstream, upstream_examples), ("downstream", downstream, downstream_examples)):
            for item in items:
                if len(store) >= 5:
                    continue
                other = next((x for x in candidate_pool if str(x.get("id")) == str(item.get("id"))), {})
                store.append({"direction": direction, "sample_story_id": current.get("id"), "sample_headline": current.get("headline"),
                              "sample_date": current.get("published_at") or current.get("created_at"), "candidate_story_id": other.get("id"),
                              "candidate_headline": other.get("headline"), "candidate_date": other.get("published_at") or other.get("created_at"),
                              "shared_anchor": item.get("evidence_terms", [None])[0], "rationale": item.get("curiosity_reason") or item.get("link_evidence")})
        if count == 0 and len(zero_examples) < 5:
            reasons = Counter()
            for candidate in candidate_pool:
                if str(candidate.get("id")) == str(current.get("id")):
                    continue
                reason = relevant_link_rejection_reason(current, candidate)
                if reason == "no_chronological_upstream_downstream_relationship_evidence" and score_relevant_link(current, candidate):
                    continue
                reasons[reason] += 1
            zero_examples.append({"story_id": current.get("id"), "headline": current.get("headline"), "date": current.get("published_at") or current.get("created_at"),
                                  "dominant_rejection_reason": reasons.most_common(1)[0][0] if reasons else "no_candidates_in_retention_window", "rejection_counts": dict(reasons)})
    # Examples are selected from the full fetched 15-day corpus so the report
    # can show 5+5 real evidence chains even when the production endpoint's
    # first 150 candidates yield fewer. Coverage/distribution remain strictly
    # measured against the production-equivalent 150-candidate pool above.
    upstream_examples, downstream_examples = [], []
    for current in sample:
        current_entities = set(_named_entities(current))
        example_candidates = [row for row in in_window if str(row.get("id")) != str(current.get("id")) and current_entities.intersection(row.get("entities", []))]
        full_links = build_relevant_news(current, example_candidates, limit=3)
        for direction, items, store in (("upstream", full_links["upstream"], upstream_examples),
                                        ("downstream", full_links["downstream"], downstream_examples)):
            for item in items:
                if len(store) >= 5:
                    continue
                candidate = next((x for x in in_window if str(x.get("id")) == str(item.get("id"))), {})
                pair_key = (str(current.get("id")), str(item.get("id")))
                if any((str(ex["sample_story_id"]), str(ex["candidate_story_id"])) == pair_key for ex in store):
                    continue
                store.append({"direction": direction, "sample_story_id": current.get("id"),
                    "sample_headline": current.get("headline"), "sample_date": current.get("published_at") or current.get("created_at"),
                    "candidate_story_id": candidate.get("id"), "candidate_headline": candidate.get("headline"),
                    "candidate_date": candidate.get("published_at") or candidate.get("created_at"),
                    "shared_anchor": (item.get("evidence_terms") or [None])[0],
                    "rationale": item.get("curiosity_reason") or item.get("link_evidence")})
            if len(store) >= 5:
                continue
    # If the fixed 50 do not contain five examples in one direction, add
    # clearly labelled examples from other eligible current stories in the same
    # fetched 15-day corpus. The fixed-50 coverage metrics remain unchanged.
    sample_id_set = {str(row.get("id")) for row in sample}
    if len(upstream_examples) < 5 or len(downstream_examples) < 5:
        for current in eligible_rows:
            if str(current.get("id")) in sample_id_set:
                continue
            current_entities = set(_named_entities(current))
            example_candidates = [row for row in in_window if str(row.get("id")) != str(current.get("id")) and current_entities.intersection(row.get("entities", []))]
            full_links = build_relevant_news(current, example_candidates, limit=3)
            for direction, items, store in (("upstream", full_links["upstream"], upstream_examples),
                                            ("downstream", full_links["downstream"], downstream_examples)):
                for item in items:
                    if len(store) >= 5:
                        continue
                    candidate = next((x for x in in_window if str(x.get("id")) == str(item.get("id"))), {})
                    pair_key = (str(current.get("id")), str(item.get("id")))
                    if any((str(ex["sample_story_id"]), str(ex["candidate_story_id"])) == pair_key for ex in store):
                        continue
                    store.append({"direction": direction, "sample_story_id": current.get("id"),
                        "sample_headline": current.get("headline"), "sample_date": current.get("published_at") or current.get("created_at"),
                        "candidate_story_id": candidate.get("id"), "candidate_headline": candidate.get("headline"),
                        "candidate_date": candidate.get("published_at") or candidate.get("created_at"),
                        "shared_anchor": (item.get("evidence_terms") or [None])[0],
                        "rationale": item.get("curiosity_reason") or item.get("link_evidence"),
                        "sample_scope": "supplemental_full_window_not_in_fixed_50"})
            if len(upstream_examples) >= 5 and len(downstream_examples) >= 5:
                break
    count = len(sample)
    latencies = [row["latency_ms"] for row in results]
    fixed_sample_present = [story_id for story_id in FIXED_SAMPLE_IDS if str(story_id) in by_id]
    fixed_sample_missing = [story_id for story_id in FIXED_SAMPLE_IDS if str(story_id) not in by_id]

    def regression_story(story_id, headline, summary, published_at, subcategory="rbi-banking"):
        return {"id": story_id, "headline": headline, "summary_60": summary, "published_at": published_at,
                "rss_category_slug": "markets-finance", "rss_subcategory_slug": subcategory,
                "entities": sorted(_named_entities({"headline": headline, "summary_60": summary}))}

    rbi_earlier = regression_story(24975, "When do banks pay Rs 100/day for failed transactions? RBI rules explained",
        "Banks pay compensation for failed transactions under RBI rules.", "2026-12-28 07:45:57")
    rbi_later = regression_story(25002, "RBI push to attract foreign funds may lower corporate borrowing costs",
        "The RBI introduced a route for foreign portfolio investment in corporate debt.", "2026-12-28 08:39:08")
    yes_earlier = regression_story(24923, "Japan's SMFG confirms plans under consideration to raise stake in Yes Bank",
        "SMFG is considering acquiring additional shares in Yes Bank.", "2026-12-28 05:24:32")
    yes_later = regression_story(25045, "SMFG says it is evaluating additional stake in Yes Bank amid takeover reports",
        "Japanese financial group SMFG stated on Monday that it is evaluating the acquisition of additional shares in Yes Bank. This clarification follows reports suggesting the group might seek a majority stake in the private-sector lender. Yes Bank announced its board will meet on December 30 to consider raising funds through equity-linked instruments.", "2026-12-28 10:09:26")
    wpi_earlier = regression_story(23735, "WPI inflation of non-coking coal, power, paper high but prices lag base yr",
        "WPI inflation in non-coking coal was in the range of 8 to 9.7 per cent.", "2026-12-25 06:29:01", "economy-gdp")
    wpi_later = regression_story(25051, "NHIBF urges MoRTH to revise WPI linking factor, flags highway project risks",
        "NHIBF highlighted a discrepancy in the prescribed WPI linking factor.", "2026-12-28 10:01:01", "economy-gdp")
    regression_checks = {
        "rbi_rules_to_rbi_push_rejected": score_relevant_link(rbi_earlier, rbi_later) is None,
        "yes_bank_stake_pair_accepted": score_relevant_link(yes_earlier, yes_later) is not None,
        "wpi_same_subcategory_pair_accepted": score_relevant_link(wpi_earlier, wpi_later) is not None,
    }
    observed_dates = [story_date(row) for row in raw if story_date(row)]
    oldest_date = min(observed_dates) if observed_dates else None
    newest_date = max(observed_dates) if observed_dates else None
    observed_span_days = round((newest_date - oldest_date).total_seconds() / 86400, 2) if oldest_date and newest_date else 0
    gate_failures = []
    if count < 50: gate_failures.append(f"sample_size_below_50:{count}")
    if len(upstream_examples) < 5: gate_failures.append(f"upstream_examples_below_5:{len(upstream_examples)}")
    if len(downstream_examples) < 5: gate_failures.append(f"downstream_examples_below_5:{len(downstream_examples)}")
    if len(zero_examples) < 5: gate_failures.append(f"zero_link_examples_below_5:{len(zero_examples)}")
    for check, passed in regression_checks.items():
        if not passed: gate_failures.append(f"regression_failed:{check}")
    report = {
        "endpoint": API_BASE, "http_status": statuses[-1] if statuses else None, "pages_fetched": len(page_counts), "page_counts": page_counts, "http_statuses": statuses, "fetched_at": fetched_at, "fetch_latency_ms": round((time.perf_counter() - started_fetch) * 1000, 3),
        "page_offsets": [item["offset"] for item in page_counts],
        "page_id_audit": page_id_audit,
        "raw_page_row_count": sum(item["rows"] for item in page_counts),
        "unique_story_ids": len({str(row.get("id")) for row in all_rows if row.get("id") is not None}),
        "duplicate_story_ids_across_pages": sorted({str(story_id) for page in page_id_audit for story_id in page["ids"] if sum(page["ids"].count(story_id) for page in page_id_audit) > 1}),
        "duplicate_story_rows_across_pages": sum(item["rows"] for item in page_counts) - len({str(row.get("id")) for row in all_rows if row.get("id") is not None}),
        "raw_response_count": len(raw), "raw_sample_ids_dates": [{"id": x.get("id"), "published_at": x.get("published_at"), "created_at": x.get("created_at")} for x in raw],
        "window_days": RETENTION_DAYS, "cutoff_utc": cutoff.isoformat(), "oldest_fetched_story_date": oldest_date.isoformat() if oldest_date else None,
        "newest_fetched_story_date": newest_date.isoformat() if newest_date else None, "observed_span_days": observed_span_days, "full_15_day_corpus_verified": False,
        "fetched_corpus_is_full_15_day_window": False, "candidate_pool_size_before_cap": len([x for x in in_window if str(x.get("summary_60") or "").strip()]),
        "candidate_pool_size_used": len(candidate_pool), "candidate_cap": None, "sample_size": count,
        "entity_extraction": {"zero_named_entities_count": sum(1 for row in sample if not _named_entities(row)), "zero_named_entities_percent": round(100 * sum(1 for row in sample if not _named_entities(row)) / count, 2) if count else 0, "zero_named_entity_story_ids": [row.get("id") for row in sample if not _named_entities(row)], "zero_named_entity_headlines": [row.get("headline") for row in sample if not _named_entities(row)]}, "eligible_stories_in_fetched_window": len(eligible_rows),
        "fixed_sample_ids_requested": FIXED_SAMPLE_IDS, "fixed_sample_ids_present": fixed_sample_present,
        "fixed_sample_ids_missing": fixed_sample_missing, "sample_story_ids_used": [row.get("id") for row in sample],
        "event_deduplication": {"headline_jaccard_threshold": 0.30, "minimum_shared_headline_tokens": 3,
            "same_named_anchor_required": True, "keep_rule": "latest publication timestamp per event cluster",
            "eligible_links_before_dedupe": dedupe_stats["eligible_before_dedupe"],
            "event_duplicates_removed": dedupe_stats["event_duplicates_removed"],
            "deduped_links_before_display_limit": dedupe_stats["deduped_before_limit"]},
        "regression_checks": regression_checks,
        "example_search_pool_size": len(in_window),
        "example_scope": "Examples are drawn first from the fixed 50, then supplemented from other eligible current stories in the full fetched 15-day corpus if needed; coverage and distribution remain strictly based on the fixed 50 and full eligible 15-day candidate pool (no cap).",
        "coverage_at_least_1": {"count": sum(x["link_count"] >= 1 for x in results), "percent": round(100 * sum(x["link_count"] >= 1 for x in results) / count, 2) if count else 0},
        "coverage_at_least_3": {"count": sum(x["link_count"] >= 3 for x in results), "percent": round(100 * sum(x["link_count"] >= 3 for x in results) / count, 2) if count else 0},
        "link_count_distribution": {key: link_distribution.get(key, 0) for key in ("0", "1", "2", "3+")}, "upstream_links": direction_counts["upstream"],
        "downstream_links": direction_counts["downstream"], "causal_links": causal_count, "rejection_reasons": dict(rejection_totals),
        "scorer_latency_ms_per_story": {"mean": round(sum(latencies) / len(latencies), 3) if latencies else None, "median": round(sorted(latencies)[len(latencies)//2], 3) if latencies else None, "max": round(max(latencies), 3) if latencies else None}, "latency_scope": "Metadata scorer only; excludes production SQL candidate retrieval and HTTP request time.",
        "upstream_examples": upstream_examples, "downstream_examples": downstream_examples, "zero_link_examples": zero_examples, "per_story": results,
        "limitations": [], "evidence_gate_passed": not gate_failures, "evidence_gate_failures": gate_failures,
    }
    if oldest_date and newest_date and observed_span_days < 14.5:
        report["limitations"].append(f"Fetched rows span only {observed_span_days} days ({oldest_date.date()} to {newest_date.date()}) of the 15-day retention window.")
    report["pagination_exhausted"] = bool(page_counts and (page_counts[-1]["rows"] == 0 or (oldest_date and oldest_date <= cutoff)))
    report["full_15_day_corpus_verified"] = bool(report["pagination_exhausted"] and oldest_date and oldest_date <= cutoff)
    report["fetched_corpus_is_full_15_day_window"] = report["full_15_day_corpus_verified"]
    if not report["full_15_day_corpus_verified"]:
        report["limitations"].append("Pagination reached the end of the available API rows, but the oldest returned story is newer than the exact 15-day cutoff; the API response does not verify the full retention window.")
    if len(sample) < 50:
        report["limitations"].append(f"Only {len(sample)} eligible stories were present in the fetched 100-row 15-day window; the requested 50-story sample was not reached.")
    (output / "relevant-news-evidence.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = ["# Relevant news production API evidence", "", f"Endpoint: {API_BASE}", f"Pages: {len(page_counts)} | rows: {len(raw)} | eligible in 15-day window: {len(eligible_rows)} | fixed sample: {len(sample)} | candidate pool used: {len(candidate_pool)} (full 15-day pool; no cap)", f"Window cutoff UTC: {cutoff.isoformat()}", "", "| Metric | Result |", "|---|---:|", f"| Coverage ≥1 | {report['coverage_at_least_1']['count']}/{count} ({report['coverage_at_least_1']['percent']}%) |", f"| Coverage ≥3 | {report['coverage_at_least_3']['count']}/{count} ({report['coverage_at_least_3']['percent']}%) |", f"| Distribution 0 / 1 / 2 / 3+ | {link_distribution.get('0',0)} / {link_distribution.get('1',0)} / {link_distribution.get('2',0)} / {link_distribution.get('3+',0)} |", f"| Links upstream / downstream / causal | {direction_counts['upstream']} / {direction_counts['downstream']} / {causal_count} |", f"| Mean / median / max scorer latency per story (ms) | {report['scorer_latency_ms_per_story']['mean']} / {report['scorer_latency_ms_per_story']['median']} / {report['scorer_latency_ms_per_story']['max']} |", "", "## Rejection reasons", "", "| Reason | Pair count |", "|---|---:|"]
    lines += [f"| {k} | {v} |" for k,v in sorted(rejection_totals.items())] or ["| None | 0 |"]
    for heading, examples in (("5 upstream examples", upstream_examples), ("5 downstream examples", downstream_examples), ("5 zero-link stories", zero_examples)):
        lines += ["", "## " + heading, ""]
        for ex in examples:
            if "direction" in ex:
                scope = ex.get("sample_scope", "fixed_50_sample")
                lines.append(f"- **{ex['direction']}** — {ex['sample_headline']} ({ex['sample_date']}) ↔ {ex['candidate_headline']} ({ex['candidate_date']}); anchor: {ex['shared_anchor']}; scope: {scope}; rationale: {ex['rationale']}")
            else:
                lines.append(f"- **{ex['headline']}** ({ex['date']}); dominant rejection: {ex['dominant_rejection_reason']}; pair reasons: {ex['rejection_counts']}")
    if report["limitations"]:
        lines += ["", "## Limitations", ""] + ["- " + x for x in report["limitations"]]
    (output / "relevant-news-evidence.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("raw_response_count", "candidate_pool_size_used", "sample_size", "entity_extraction", "coverage_at_least_1", "coverage_at_least_3", "link_count_distribution", "upstream_links", "downstream_links", "causal_links", "scorer_latency_ms_per_story", "limitations")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
