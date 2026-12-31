"""Background RSS poller and automatic summary backfill."""

import logging
import threading
import time
import json

from config import get_section
from database import db_connection
from ingestion import _known_normalized_hashes, clean_rss_article_text, ensure_story_content, fetch_rss_feed, ingest_feed, load_reference_data  # compatibility import; no preload calls
from rss_taxonomy import TAXONOMY_VERSION, classify_rss
from business_relevance import business_relevance_reason
from matchmaker import MatchmakerQuotaExhausted, match_story
from summarization import clean_summary_text, get_configured_summarizer, upsert_story_summary, validate_summary_word_count
from llm_summarization import SummaryRunBudget

_logger = logging.getLogger("businessnewsapp.poller")


def poll_interval_seconds() -> int:
    """Return the configured RSS polling interval in seconds (minimum 60s)."""
    try:
        minutes = int(get_section("ingestion").get("poll_interval_minutes", 5))
        return max(60, minutes * 60)
    except (TypeError, ValueError):
        return 300


def retention_days() -> int:
    """Return the configured story retention in days (minimum 1, default 15)."""
    try:
        return max(1, int(get_section("ingestion").get("retention_days", 15)))
    except (TypeError, ValueError):
        return 15


def backfill_missing_content(limit: int = 50) -> int:
    """Fetch full text for stories missing content, newest first.

    Also upgrades an Uncategorized story when the fetched text classifies
    clearly (same taxonomy threshold; never downgrades a categorized story).
    Returns the number of stories whose content was filled.
    """
    with db_connection() as conn:
        rows = conn.execute(
            "SELECT id, headline, rss_category_slug FROM stories "
            "WHERE content IS NULL OR content = '' "
            "ORDER BY published_at DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    filled = 0
    for row in rows:
        text = ensure_story_content(row["id"])
        if not text:
            continue
        filled += 1
        with db_connection() as conn:
            conn.execute("UPDATE stories SET content = ? WHERE id = ?", (text, row["id"]))
            conn.commit()
        if str(row["rss_category_slug"] or "") == "uncategorized":
            try:
                result = classify_rss(row["headline"] or "", text[:4000])
            except Exception:
                result = {}
            new_slug = str(result.get("category_slug") or "")
            if new_slug and new_slug != "uncategorized":
                with db_connection() as conn:
                    conn.execute(
                        "UPDATE stories SET rss_category_slug = ?, rss_subcategory_slug = ?, "
                        "rss_taxonomy_version = ? WHERE id = ?",
                        (new_slug, result.get("subcategory_slug", ""), TAXONOMY_VERSION, row["id"]),
                    )
                    conn.commit()
    return filled


def _select_due_sources(conn, limit: int = 5):
    """Select enabled sources with the oldest attempt timestamp first."""
    return conn.execute(
        "SELECT id, name, rss_url FROM sources WHERE enabled = 1 "
        "ORDER BY CASE WHEN last_fetched_at IS NULL OR last_fetched_at = '' THEN 0 ELSE 1 END, "
        "last_fetched_at ASC, id ASC LIMIT ?",
        (limit,),
    ).fetchall()


def _reconciliation_is_valid(found, beyond_cap, examined, duplicates, invalid, processing_errors, inserted):
    return (
        found == beyond_cap + examined
        and examined == duplicates + invalid + processing_errors + inserted
    )



def _upgrade_extractive_summaries(summary_budget, run_deadline, limit: int = 5) -> dict:
    """Upgrade oldest extractive summaries after new-story work has priority."""
    metrics = {"upgrade_selected": 0, "upgrade_ok": 0, "upgrade_failed": 0}
    if limit <= 0 or not summary_budget.can_attempt(run_deadline):
        return metrics
    with db_connection() as conn:
        rows = conn.execute(
            "SELECT s.id, s.headline, s.content, s.source_url, s.source_name, s.rss_category_slug "
            "FROM stories s JOIN article_summaries a ON a.story_id = s.id "
            "WHERE a.id = (SELECT MAX(a2.id) FROM article_summaries a2 WHERE a2.story_id = s.id) "
            "AND a.model_name = 'extractive-summarizer-v3' "
            "ORDER BY s.published_at ASC, s.id ASC LIMIT ?",
            (min(5, max(0, int(limit))),),
        ).fetchall()
    metrics["upgrade_selected"] = len(rows)
    from types import SimpleNamespace
    for index, row in enumerate(rows):
        if not summary_budget.can_attempt(run_deadline):
            metrics["upgrade_failed"] += len(rows) - index
            break
        try:
            story_classification = {"category_slug": row["rss_category_slug"] or "uncategorized"}
        except (KeyError, IndexError, TypeError):
            # Compatibility with lightweight row fixtures and legacy callers that
            # do not project the taxonomy field; production query includes it.
            story_classification = None
        summary, metadata = summary_budget.summarize(
            row["headline"] or "", row["content"] or "",
            row["source_name"] or "", row["source_url"] or "",
            hard_deadline=run_deadline,
            classification=story_classification,
        )
        if metadata.get("provider") == "extractive" or not summary:
            metrics["upgrade_failed"] += 1
            continue
        try:
            with db_connection() as conn:
                upsert_story_summary(
                    conn, row["id"], summary,
                    SimpleNamespace(model_name=metadata["model_name"], model_version=metadata["model_version"]),
                )
                conn.commit()
            metrics["upgrade_ok"] += 1
        except Exception as exc:
            metrics["upgrade_failed"] += 1
            _logger.warning("[poller] extractive summary upgrade write failed error_type=%s", type(exc).__name__)
    return metrics



def _retry_pending_story_pipeline(summary_budget, run_deadline, limit: int = 3) -> dict:
    """Retry old pending business stories after their first summary/index attempt failed."""
    metrics = {
        "pending_retry_selected": 0,
        "pending_retry_summarized": 0,
        "pending_retry_completed": 0,
        "pending_retry_failed": 0,
        "pending_retry_rejected": 0,
        "pending_retry_summary_unavailable": 0,
    }
    if limit <= 0 or time.perf_counter() >= run_deadline:
        return metrics
    with db_connection() as conn:
        rows = conn.execute(
            """SELECT s.id, s.headline, s.summary_60, s.content, s.source_url,
                      s.source_name, s.rss_category_slug, s.created_at AS story_created_at,
                      n.created_at AS index_created_at, n.updated_at
               FROM stories s
               JOIN story_index_notes n ON n.story_id = s.id
               WHERE s.moderation_status = 'pending'
                 AND n.status = 'pending'
                 AND n.updated_at <= datetime('now', '-10 minutes')
               ORDER BY n.updated_at ASC, s.id ASC
               LIMIT ?""",
            (min(5, max(0, int(limit))),),
        ).fetchall()
    metrics["pending_retry_selected"] = len(rows)
    for row in rows:
        story_id = int(row["id"])
        headline = str(row["headline"] or "")
        retry_count = int(str(row["updated_at"] or "") > str(row["index_created_at"] or ""))
        reason = business_relevance_reason(
            headline, {"category_slug": row["rss_category_slug"] or ""}
        )
        if reason:
            with db_connection() as conn:
                conn.execute(
                    "UPDATE stories SET moderation_status = 'rejected' WHERE id = ? AND moderation_status = 'pending'",
                    (story_id,),
                )
                conn.execute(
                    "UPDATE story_index_notes SET updated_at = CURRENT_TIMESTAMP WHERE story_id = ?",
                    (story_id,),
                )
                conn.commit()
            metrics["pending_retry_rejected"] += 1
            print("PENDING_STORY_RETRY " + json.dumps({
                "story_id": story_id, "status": "rejected_non_business", "reason": reason,
            }, sort_keys=True, separators=(",", ":")))
            continue

        summary = str(row["summary_60"] or "").strip()
        if not summary:
            content = str(row["content"] or "").strip()
            if not content:
                content = ensure_story_content(story_id)
            content = clean_rss_article_text(content, headline)
            if content:
                summary, metadata = summary_budget.summarize(
                    headline,
                    content,
                    str(row["source_name"] or ""),
                    str(row["source_url"] or ""),
                    hard_deadline=run_deadline,
                    classification={"category_slug": row["rss_category_slug"] or ""},
                )
                summary = validate_summary_word_count(
                    clean_summary_text(summary, headline=headline)
                )
                if summary:
                    from types import SimpleNamespace
                    with db_connection() as conn:
                        upsert_story_summary(
                            conn, story_id, summary,
                            SimpleNamespace(
                                model_name=metadata.get("model_name", "extractive-summarizer-v3"),
                                model_version=metadata.get("model_version", "v3"),
                            ),
                        )
                        conn.commit()
                    metrics["pending_retry_summarized"] += 1
            if not summary:
                with db_connection() as conn:
                    conn.execute(
                        "UPDATE story_index_notes SET updated_at = CURRENT_TIMESTAMP WHERE story_id = ?",
                        (story_id,),
                    )
                    conn.commit()
                metrics["pending_retry_summary_unavailable"] += 1
                if retry_count >= 1:
                    with db_connection() as conn:
                        conn.execute(
                            "UPDATE stories SET moderation_status = 'rejected' WHERE id = ? AND moderation_status = 'pending'",
                            (story_id,),
                        )
                        conn.execute(
                            "UPDATE story_index_notes SET updated_at = CURRENT_TIMESTAMP WHERE story_id = ?",
                            (story_id,),
                        )
                        conn.commit()
                    metrics["pending_retry_rejected"] += 1
                else:
                    with db_connection() as conn:
                        conn.execute(
                            "UPDATE story_index_notes SET updated_at = CURRENT_TIMESTAMP WHERE story_id = ?",
                            (story_id,),
                        )
                        conn.commit()
                print("PENDING_STORY_RETRY " + json.dumps({
                    "story_id": story_id,
                    "status": "summary_unavailable_failed_twice_rejected" if retry_count >= 1 else "summary_unavailable",
                    "retry_count": retry_count + 1,
                }, sort_keys=True, separators=(",", ":")))
                continue

        if time.perf_counter() >= run_deadline:
            metrics["pending_retry_failed"] += 1
            break
        try:
            with db_connection() as conn:
                result = match_story(conn, story_id)
                conn.commit()
                conn.execute(
                    "UPDATE story_index_notes SET updated_at = CURRENT_TIMESTAMP WHERE story_id = ?",
                    (story_id,),
                )
                conn.commit()
            status = str(result.get("status") or "unknown")
            if status in {"complete", "already_complete"}:
                metrics["pending_retry_completed"] += 1
            else:
                metrics["pending_retry_failed"] += 1
                if status == "summary_gate_failed":
                    with db_connection() as conn:
                        conn.execute(
                            "UPDATE stories SET summary_60 = '' WHERE id = ? AND moderation_status = 'pending'",
                            (story_id,),
                        )
                        conn.commit()
                elif retry_count >= 1:
                    with db_connection() as conn:
                        conn.execute(
                            "UPDATE stories SET moderation_status = 'rejected' WHERE id = ? AND moderation_status = 'pending'",
                            (story_id,),
                        )
                        conn.commit()
                    metrics["pending_retry_rejected"] += 1
                    status = status + "_failed_twice_rejected"
            print("PENDING_STORY_RETRY " + json.dumps({
                "story_id": story_id, "status": status,
                "retry_count": retry_count + 1,
                "connections": int(result.get("connections", 0)),
            }, sort_keys=True, separators=(",", ":")))
        except MatchmakerQuotaExhausted:
            # Quota exhaustion is transient: defer without counting toward
            # the two-strike rejection, or a quota window would permanently
            # reject healthy pending stories minutes after ingestion.
            with db_connection() as conn:
                conn.execute(
                    "UPDATE story_index_notes SET updated_at = CURRENT_TIMESTAMP WHERE story_id = ?",
                    (story_id,),
                )
                conn.commit()
            metrics["pending_retry_failed"] += 1
            print("PENDING_STORY_RETRY " + json.dumps({
                "story_id": story_id,
                "status": "quota_deferred",
                "retry_count": retry_count + 1,
            }, sort_keys=True, separators=(",", ":")))
        except Exception as exc:
            with db_connection() as conn:
                if retry_count >= 1:
                    conn.execute(
                        "UPDATE stories SET moderation_status = 'rejected' WHERE id = ? AND moderation_status = 'pending'",
                        (story_id,),
                    )
                conn.execute(
                    "UPDATE story_index_notes SET updated_at = CURRENT_TIMESTAMP WHERE story_id = ?",
                    (story_id,),
                )
                conn.commit()
            metrics["pending_retry_failed"] += 1
            if retry_count >= 1:
                metrics["pending_retry_rejected"] += 1
            print("PENDING_STORY_RETRY " + json.dumps({
                "story_id": story_id,
                "status": "exception_failed_twice_rejected" if retry_count >= 1 else "exception",
                "retry_count": retry_count + 1,
                "error_type": type(exc).__name__,
            }, sort_keys=True, separators=(",", ":")))
    return metrics


def poll_once(job_id=None, run_maintenance: bool = True, source_limit: int = 5, entry_limit: int = 10, soft_budget_seconds: int = 210, phase_timings=None, process_started_at=None) -> dict:
    """Process oldest-due enabled sources serially within a soft deadline."""
    started = time.perf_counter()
    if phase_timings is not None and process_started_at is not None:
        phase_timings["ingestion_pass_start"] = int((started - process_started_at) * 1000)
    deadline = started + max(1, soft_budget_seconds)
    totals = {
        "sources": 0, "found": 0, "beyond_cap": 0, "examined": 0,
        "inserted": 0, "duplicates_skipped": 0, "invalid_skipped": 0,
        "business_relevance_rejected": 0,
        "processing_errors": 0, "source_errors": 0,
        "fetch_ms": 0, "dedup_ms": 0,
        "summary_ms": 0, "db_ms": 0,
        "matchmaker_ms": 0, "matchmaker_attempted": 0,
        "matchmaker_completed": 0, "matchmaker_failed": 0,
        "pending_retry_selected": 0, "pending_retry_summarized": 0,
        "pending_retry_completed": 0, "pending_retry_failed": 0,
        "pending_retry_rejected": 0, "pending_retry_summary_unavailable": 0,
        "deadline_hit": False,
    }
    summary_budget = SummaryRunBudget()
    error_log_budget = {"logged": 0, "limit": 10}
    db_started = time.perf_counter()
    with db_connection() as conn:
        sources = _select_due_sources(conn, source_limit)
    totals["db_ms"] += int((time.perf_counter() - db_started) * 1000)
    if phase_timings is not None and process_started_at is not None:
        phase_timings["sources_selected"] = int((time.perf_counter() - process_started_at) * 1000)
    with db_connection() as conn:
        reference_data = load_reference_data(conn)
    # Run-local set contains only candidates inserted during this pass (max 50).
    known_hashes = set()

    for source in sources:
        if time.perf_counter() >= deadline:
            totals["deadline_hit"] = True
            break
        totals["sources"] += 1
        fetch_started = time.perf_counter()
        try:
            feed = fetch_rss_feed(source["rss_url"], 8)
        except Exception as exc:
            _logger.warning("[poller] %s fetch failed: %s", source["name"], exc)
            feed = None
        if not feed:
            totals["source_errors"] += 1
        totals["fetch_ms"] += int((time.perf_counter() - fetch_started) * 1000)
        # Update after every fetch attempt, including failures, so failed sources rotate too.
        db_started = time.perf_counter()
        with db_connection() as conn:
            conn.execute(
                "UPDATE sources SET last_fetched_at = CURRENT_TIMESTAMP, last_error = ? WHERE id = ?",
                (None if feed else "Failed to fetch feed", source["id"]),
            )
            conn.commit()
        totals["db_ms"] += int((time.perf_counter() - db_started) * 1000)
        source_metrics = {
            "dedup_ms": 0, "summary_ms": 0, "db_ms": 0,
            "matchmaker_ms": 0, "matchmaker_attempted": 0,
            "matchmaker_completed": 0, "matchmaker_failed": 0,
            "business_relevance_rejected": 0,
        }
        try:
            result = ingest_feed(
                source["id"], source["rss_url"], source["name"], job_id=job_id,
                feed_data=feed, feed_fetched=True, known_hashes=known_hashes,
                max_entries=entry_limit, metrics=source_metrics,
                summary_budget=summary_budget, error_log_budget=error_log_budget, reference_data=reference_data,
            )
            totals["found"] += result.get("articles_found", 0)
            totals["beyond_cap"] += result.get("beyond_cap", 0)
            totals["examined"] += result.get("examined", 0)
            totals["inserted"] += result.get("articles_processed", 0)
            totals["duplicates_skipped"] += result.get("duplicates_skipped", 0)
            totals["invalid_skipped"] += result.get("invalid_skipped", 0)
            totals["business_relevance_rejected"] += source_metrics["business_relevance_rejected"]
            totals["processing_errors"] += result.get("processing_errors", 0)
            print("SOURCE_INGEST_METRICS " + json.dumps({
                "source": source["name"],
                "found": result.get("articles_found", 0),
                "examined": result.get("examined", 0),
                "inserted": result.get("articles_processed", 0),
                "duplicates": result.get("duplicates_skipped", 0),
                "invalid": result.get("invalid_skipped", 0),
                "business_relevance_rejected": source_metrics["business_relevance_rejected"],
                "errors": result.get("errors", 0),
            }, sort_keys=True, separators=(",", ":")))
        except Exception as exc:
            totals["source_errors"] += 1
            print("SOURCE_INGEST_METRICS " + json.dumps({
                "source": source["name"], "status": "fetch_or_ingest_failed",
                "error_type": type(exc).__name__,
            }, sort_keys=True, separators=(",", ":")))
            _logger.warning("[poller] %s failed: %s", source["name"], type(exc).__name__)
        for key in (
            "dedup_ms", "summary_ms", "db_ms", "matchmaker_ms",
            "matchmaker_attempted", "matchmaker_completed", "matchmaker_failed",
            "business_relevance_rejected",
        ):
            totals[key] += source_metrics[key]

    # New stories have priority; then retry bounded, older pending business stories.
    try:
        totals.update(_retry_pending_story_pipeline(summary_budget, deadline, limit=3))
    except Exception as exc:
        _logger.warning("[poller] pending story retry failed error_type=%s", type(exc).__name__)
    # Upgrade only with remaining shared LLM budget and before the poller's soft run deadline.
    if phase_timings is not None and process_started_at is not None:
        phase_timings["upgrade_phase_start"] = int((time.perf_counter() - process_started_at) * 1000)
    try:
        totals.update(_upgrade_extractive_summaries(summary_budget, deadline, limit=5))
    except Exception as exc:
        _logger.warning("[poller] extractive summary upgrade failed error_type=%s", type(exc).__name__)
        totals.update({"upgrade_selected": 0, "upgrade_ok": 0, "upgrade_failed": 0})
    if phase_timings is not None and process_started_at is not None:
        phase_timings["upgrade_phase_end"] = int((time.perf_counter() - process_started_at) * 1000)

    finished = time.perf_counter()
    if phase_timings is not None and process_started_at is not None:
        phase_timings["ingestion_pass_end"] = int((finished - process_started_at) * 1000)
    totals["deadline_hit"] = totals["deadline_hit"] or finished >= deadline
    totals["total_ms"] = int((finished - started) * 1000)
    totals["ingestion_elapsed_ms"] = totals["total_ms"]
    totals["duplicates"] = totals["duplicates_skipped"]
    totals["invalid"] = totals["invalid_skipped"]
    totals["reconciliation_valid"] = _reconciliation_is_valid(
        totals["found"], totals["beyond_cap"], totals["examined"],
        totals["duplicates_skipped"], totals["invalid_skipped"],
        totals["processing_errors"], totals["inserted"],
    )
    totals.update(summary_budget.metrics())
    print("INGESTION_METRICS " + json.dumps(totals, sort_keys=True, separators=(",", ":")))
    try:
        with db_connection() as conn:
            pending_summary = conn.execute(
                "SELECT COUNT(*) FROM stories WHERE moderation_status = 'pending' "
                "AND (summary_60 IS NULL OR TRIM(summary_60) = '')"
            ).fetchone()[0]
            oldest_pending_summary = conn.execute(
                "SELECT MIN(created_at) FROM stories WHERE moderation_status = 'pending' "
                "AND (summary_60 IS NULL OR TRIM(summary_60) = '')"
            ).fetchone()[0]
            pending_index_total = conn.execute(
                "SELECT COUNT(*) FROM story_index_notes WHERE status = 'pending'"
            ).fetchone()[0]
            pending_index = conn.execute(
                "SELECT COUNT(*) FROM story_index_notes n JOIN stories s ON s.id = n.story_id "
                "WHERE n.status = 'pending' AND s.moderation_status = 'pending'"
            ).fetchone()[0]
            oldest_pending_index = conn.execute(
                "SELECT MIN(s.created_at) FROM story_index_notes n "
                "JOIN stories s ON s.id = n.story_id "
                "WHERE n.status = 'pending' AND s.moderation_status = 'pending'"
            ).fetchone()[0]
            pending_sample = conn.execute(
                """SELECT s.id, s.headline, s.rss_category_slug, s.created_at,
                          n.created_at AS index_created_at, n.updated_at AS index_updated_at,
                          LENGTH(TRIM(COALESCE(s.summary_60, ''))) AS summary_chars,
                          LENGTH(TRIM(COALESCE(s.content, ''))) AS content_chars
                   FROM stories s JOIN story_index_notes n ON n.story_id = s.id
                   WHERE s.moderation_status = 'pending' AND n.status = 'pending'
                   ORDER BY n.updated_at ASC, s.id ASC LIMIT 20"""
            ).fetchall()
            latest_rows = conn.execute(
                "SELECT id, headline, source_name, rss_category_slug, published_at, created_at, moderation_status "
                "FROM stories ORDER BY created_at DESC, id DESC LIMIT 20"
            ).fetchall()
            latest_50_rows = conn.execute(
                "SELECT id, headline, source_name, rss_category_slug, published_at, created_at, moderation_status "
                "FROM stories ORDER BY created_at DESC, id DESC LIMIT 50"
            ).fetchall()
            created_24h = conn.execute(
                "SELECT COUNT(*) FROM stories WHERE created_at >= datetime('now', '-24 hours')"
            ).fetchone()[0]
            gap_rows = conn.execute(
                "SELECT created_at FROM stories "
                "WHERE created_at >= datetime('now', '-48 hours') "
                "ORDER BY created_at ASC"
            ).fetchall()
            gap_hours = 0.0
            gap_from_utc = None
            gap_to_utc = None
            previous = None
            from datetime import datetime
            from statistics import median
            for row in gap_rows:
                value = str(row["created_at"] or "")
                try:
                    current = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue
                if previous is not None:
                    current_gap = (current - previous).total_seconds() / 3600
                    if current_gap > gap_hours:
                        gap_hours = current_gap
                        gap_from_utc = previous.strftime("%Y-%m-%d %H:%M:%S")
                        gap_to_utc = current.strftime("%Y-%m-%d %H:%M:%S")
                previous = current

            latest_20 = []
            delays = []
            for row in latest_rows:
                item = dict(row)
                try:
                    created = datetime.strptime(str(item["created_at"]), "%Y-%m-%d %H:%M:%S")
                    published = datetime.strptime(str(item["published_at"]), "%Y-%m-%d %H:%M:%S")
                    delay = round((created - published).total_seconds() / 60, 1)
                except (TypeError, ValueError):
                    delay = None
                item["delay_minutes"] = delay
                if delay is not None:
                    delays.append(delay)
                latest_20.append(item)
            sorted_delays = sorted(delays)
            p90_delay = sorted_delays[max(0, int((0.9 * len(sorted_delays) + 0.999999)) - 1)] if sorted_delays else None
            median_delay = round(median(sorted_delays), 1) if sorted_delays else None

            non_business_latest_50 = []
            approved_non_business_latest_50 = []
            for row in latest_50_rows:
                item = dict(row)
                reason = business_relevance_reason(
                    item.get("headline"),
                    {"category_slug": item.get("rss_category_slug") or ""},
                )
                if reason:
                    entry = {
                        "id": int(item["id"]),
                        "headline": str(item.get("headline") or ""),
                        "source_name": str(item.get("source_name") or ""),
                        "category": str(item.get("rss_category_slug") or ""),
                        "moderation_status": str(item.get("moderation_status") or ""),
                        "reason": reason,
                    }
                    non_business_latest_50.append(entry)
                    if entry["moderation_status"] == "approved":
                        approved_non_business_latest_50.append(entry)
        print("INGESTION_SNAPSHOT " + json.dumps({
            "pending_without_summary": int(pending_summary or 0),
            "pending_matchmaker_index": int(pending_index or 0),
            "pending_matchmaker_index_total": int(pending_index_total or 0),
            "oldest_pending_matchmaker_created_at_utc": oldest_pending_index,
            "pending_story_sample": [dict(row) for row in pending_sample],
            "oldest_pending_without_summary_created_at_utc": oldest_pending_summary,
            "stories_created_24h": int(created_24h or 0),
            "longest_created_at_gap_hours_last_48h": round(gap_hours, 2),
            "longest_created_at_gap_from_utc": gap_from_utc,
            "longest_created_at_gap_to_utc": gap_to_utc,
            "latest_20": latest_20,
            "latest_20_delay_median_minutes": median_delay,
            "latest_20_delay_p90_minutes": p90_delay,
            "latest_50_non_business_count": len(non_business_latest_50),
            "latest_50_approved_non_business_count": len(approved_non_business_latest_50),
            "latest_50_non_business_examples": non_business_latest_50[:20],
        }, sort_keys=True, separators=(",", ":")))
    except Exception as snapshot_exc:
        print("INGESTION_SNAPSHOT_FAILED error_type=" + type(snapshot_exc).__name__)
    if not run_maintenance:
        return totals
    try:
        filled = backfill_missing_content()
        if filled:
            _logger.info("[poller] content backfill filled %d stories", filled)
    except Exception as exc:
        _logger.warning("[poller] content backfill failed: %s", exc)
    try:
        with db_connection() as conn:
            rows = conn.execute(
                "SELECT id, headline, content, source_name FROM stories "
                "WHERE moderation_status = 'approved' AND (summary_60 IS NULL OR summary_60 = '') LIMIT 50"
            ).fetchall()
        if rows:
            prepared = []
            for row in rows:
                content = (row["content"] or "").strip()
                if not content:
                    content = ensure_story_content(row["id"]).strip()
                prepared.append((row["id"], row["headline"], content, row["source_name"] or ""))
            summ = get_configured_summarizer()
            stored = 0
            with db_connection() as conn:
                for story_id, headline, content, source_name in prepared:
                    summary = validate_summary_word_count(
                        summ.summarize(headline, content, source_name), max_words=summ.max_words
                    )
                    if summary:
                        upsert_story_summary(conn, story_id, summary, summ)
                        stored += 1
                conn.commit()
            _logger.info("[poller] summarized %d stories", stored)
    except Exception as exc:
        _logger.warning("[poller] summarize failed: %s", exc)
    return totals


def _poller_loop(stop_event: threading.Event) -> None:
    interval = poll_interval_seconds()
    _logger.info("[poller] started; interval = %d seconds", interval)
    while not stop_event.is_set():
        try:
            poll_once()
        except Exception as exc:
            _logger.warning("[poller] cycle failed: %s", exc)
        stop_event.wait(interval)


def start_poller_thread() -> tuple[threading.Thread, threading.Event]:
    """Start the background poller daemon thread and return (thread, stop_event)."""
    stop_event = threading.Event()
    thread = threading.Thread(
        target=_poller_loop,
        args=(stop_event,),
        daemon=True,
        name="news-poller",
    )
    thread.start()
    return thread, stop_event
