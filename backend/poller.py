"""Background RSS poller and automatic summary backfill."""

import logging
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Optional

from config import get_section
from database import db_connection, ensure_source_health
from ingestion import ensure_story_content, fetch_rss_feed_ex, ingest_feed, prune_old_stories
from rss_taxonomy import TAXONOMY_VERSION, classify_rss
from summarization import get_configured_summarizer, upsert_story_summary, validate_summary_word_count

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


def backfill_missing_summaries(limit: int = 50) -> int:
    """Write 60-word summaries for approved stories missing summary_60.

    Uses stored article text, fetching full text when missing (resolved
    outside any write transaction to avoid SQLite locking). Empty results
    are left for a later retry instead of storing an empty row every run.
    Returns the number of summaries stored.
    """
    with db_connection() as conn:
        rows = conn.execute(
            "SELECT id, headline, content, source_name FROM stories "
            "WHERE moderation_status = 'approved' AND (summary_60 IS NULL OR summary_60 = '') "
            "LIMIT ?",
            (limit,),
        ).fetchall()
    if not rows:
        return 0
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
                summ.summarize(headline, content, source_name),
                max_words=summ.max_words,
            )
            if summary:
                upsert_story_summary(conn, story_id, summary, summ)
                stored += 1
        conn.commit()
    _logger.info("[poller] summary backfill stored %d summaries", stored)
    return stored


def failure_alert_threshold() -> int:
    """Consecutive failures before a publisher is flagged in logs and /ops/status."""
    try:
        return max(1, int(get_section("ingestion").get("failure_alert_threshold", 5)))
    except (TypeError, ValueError):
        return 5


def backoff_seconds(consecutive_failures: int, base: int = 60, cap: int = 1800) -> int:
    """Bounded exponential backoff with jitter (~60, 120, 240, ... capped)."""
    exp = base * (2 ** max(0, consecutive_failures - 1))
    jittered = int(min(cap, exp) * (0.8 + random.random() * 0.4))
    return max(30, min(cap, jittered))


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _retry_due(next_retry_at: Optional[str], now: str) -> bool:
    """True when a publisher with no (or an expired) cooldown is due for a fetch."""
    return not next_retry_at or next_retry_at <= now


def record_source_health(conn, source_id: int, ok: bool, error: Optional[str] = None,
                         retry_after: Optional[int] = None) -> tuple:
    """Upsert per-publisher health; failures set a cooldown, never disable the source.

    Returns (consecutive_failures, next_retry_at).
    """
    now = _utc_now()
    row = conn.execute(
        "SELECT consecutive_failures FROM source_health WHERE source_id = ?",
        (source_id,),
    ).fetchone()
    failures = int(row[0] or 0) if row else 0
    if ok:
        conn.execute(
            "INSERT INTO source_health (source_id, last_attempt, last_success, last_error, "
            "consecutive_failures, next_retry_at, updated_at) VALUES (?, ?, ?, NULL, 0, NULL, ?) "
            "ON CONFLICT(source_id) DO UPDATE SET last_attempt = excluded.last_attempt, "
            "last_success = excluded.last_success, last_error = NULL, consecutive_failures = 0, "
            "next_retry_at = NULL, updated_at = excluded.updated_at",
            (source_id, now, now, now),
        )
        conn.commit()
        return 0, None
    failures += 1
    delay = int(retry_after) if retry_after else backoff_seconds(failures)
    next_retry = (datetime.now(timezone.utc) + timedelta(seconds=delay)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "INSERT INTO source_health (source_id, last_attempt, last_error, consecutive_failures, "
        "next_retry_at, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(source_id) DO UPDATE SET last_attempt = excluded.last_attempt, "
        "last_error = excluded.last_error, consecutive_failures = excluded.consecutive_failures, "
        "next_retry_at = excluded.next_retry_at, updated_at = excluded.updated_at",
        (source_id, now, (error or "fetch failed")[:300], failures, next_retry, now),
    )
    conn.commit()
    return failures, next_retry


def finish_ingestion_job(conn, job_id, status_override=None, error_details=None) -> str:
    """Finalize an ingestion_jobs row from ITS per-feed runs (job_id only, never timestamps)."""
    agg = conn.execute(
        "SELECT COALESCE(SUM(articles_found), 0), COALESCE(SUM(articles_processed), 0), "
        "COALESCE(SUM(errors_count), 0), "
        "COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0), "
        "COALESCE(SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END), 0), "
        "COALESCE(SUM(CASE WHEN status = 'running' THEN 1 ELSE 0 END), 0) "
        "FROM ingestion_runs WHERE job_id = ?",
        (job_id,),
    ).fetchone()
    found, processed, errors, failed_runs, completed_runs, running_runs = (int(v or 0) for v in agg)
    if status_override:
        status = status_override
    elif errors or failed_runs or running_runs:
        status = "partial" if completed_runs else "failed"
    else:
        status = "completed"
    if error_details is None and failed_runs:
        error_details = f"{failed_runs} feed run(s) failed"
    conn.execute(
        "UPDATE ingestion_jobs SET completed_at = datetime('now'), status = ?, "
        "articles_found = ?, articles_processed = ?, errors_count = ?, error_details = ? "
        "WHERE id = ?",
        (status, found, processed, errors, error_details, job_id),
    )
    conn.commit()
    return status


def poll_once(job_id=None, run_maintenance: bool = True) -> dict:
    """Ingest enabled sources; optionally run slower content/summary maintenance."""
    try:
        with db_connection() as conn:
            removed = prune_old_stories(conn, retention_days=retention_days())
            conn.commit()
            if removed:
                _logger.info("[poller] pruned %d stories older than %d days", removed, retention_days())
    except Exception as exc:
        _logger.warning("[poller] prune failed: %s", exc)
    with db_connection() as conn:
        ensure_source_health(conn)
        conn.commit()
        sources = conn.execute("SELECT id, name, rss_url FROM sources WHERE enabled = 1").fetchall()
        cooldowns = {
            row["source_id"]: row["next_retry_at"]
            for row in conn.execute("SELECT source_id, next_retry_at FROM source_health").fetchall()
        }

    # Publishers inside their backoff window are skipped this cycle; they stay
    # enabled and are retried automatically once the cooldown passes.
    now = _utc_now()
    due_sources = [s for s in sources if _retry_due(cooldowns.get(s["id"]), now)]
    backed_off = len(sources) - len(due_sources)
    if backed_off:
        _logger.info("[poller] %d source(s) in backoff window; %d due this cycle", backed_off, len(due_sources))

    # Fetch due publisher feeds concurrently, then write stories serially. This
    # keeps slow publishers from holding up every source behind them.
    fetched = {}
    if due_sources:
        workers = min(8, len(due_sources))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="rss-fetch") as pool:
            futures = {pool.submit(fetch_rss_feed_ex, source["rss_url"], 8): source for source in due_sources}
            for future in as_completed(futures):
                source = futures[future]
                try:
                    fetched[source["id"]] = future.result()
                except Exception as exc:
                    _logger.warning("[poller] %s fetch failed: %s", source["name"], exc)
                    fetched[source["id"]] = {"feed": None, "error": str(exc)[:300], "retry_after": None}

    found_total = processed_total = errors_total = fetch_failures = 0
    threshold = failure_alert_threshold()
    for source in due_sources:
        fetched_result = fetched.get(source["id"]) or {"feed": None, "error": "no fetch result", "retry_after": None}
        ok = fetched_result.get("feed") is not None
        try:
            result = ingest_feed(
                source["id"], source["rss_url"], source["name"], job_id=job_id,
                feed_data=fetched_result.get("feed"), feed_fetched=True,
            )
            found_total += result.get("articles_found", 0)
            processed_total += result.get("articles_processed", 0)
            errors_total += result.get("errors", 0)
            _logger.info(
                "[poller] %s: found=%d processed=%d errors=%d",
                source["name"],
                result.get("articles_found", 0),
                result.get("articles_processed", 0),
                result.get("errors", 0),
            )
        except Exception as exc:
            errors_total += 1
            ok = False
            fetched_result = {"error": str(exc)[:300], "retry_after": fetched_result.get("retry_after")}
            _logger.warning("[poller] %s failed: %s", source["name"], exc)
        try:
            with db_connection() as conn:
                failures, next_retry = record_source_health(
                    conn, source["id"], ok=ok,
                    error=None if ok else fetched_result.get("error"),
                    retry_after=fetched_result.get("retry_after"),
                )
            if not ok:
                fetch_failures += 1
                if failures >= threshold:
                    _logger.error(
                        "[poller] ALERT: %s failing %d consecutive time(s); last error: %s; next retry %s (source stays enabled)",
                        source["name"], failures, fetched_result.get("error"), next_retry,
                    )
        except Exception as exc:
            _logger.warning("[poller] health record failed for %s: %s", source["name"], exc)

    stats = {
        "sources_total": len(sources),
        "sources_due": len(due_sources),
        "sources_backed_off": backed_off,
        "fetch_failures": fetch_failures,
        "articles_found": found_total,
        "articles_processed": processed_total,
        "errors": errors_total,
    }

    if not run_maintenance:
        _logger.info("[poller] skipped slow content and summary maintenance in scheduled hot path")
        return stats

    try:
        filled = backfill_missing_content()
        if filled:
            _logger.info("[poller] content backfill filled %d stories", filled)
    except Exception as exc:
        _logger.warning("[poller] content backfill failed: %s", exc)

    try:
        stored = backfill_missing_summaries()
        if stored:
            _logger.info("[poller] summary backfill stored %d summaries", stored)
    except Exception as exc:
        _logger.warning("[poller] summarize failed: %s", exc)

    return stats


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
