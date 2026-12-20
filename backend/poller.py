"""Background RSS poller and automatic summary backfill."""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from config import get_section
from database import db_connection
from ingestion import _auto_approve, ensure_story_content, fetch_rss_feed, ingest_feed, prune_old_stories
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


def poll_once(job_id=None, run_maintenance: bool = True, concurrent_fetch: bool = True) -> None:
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
        sources = conn.execute("SELECT id, name, rss_url FROM sources WHERE enabled = 1").fetchall()

    # Fetch publisher feeds concurrently, then write stories serially. This keeps
    # slow publishers from holding up every source behind them.
    fetched = {}
    if sources and concurrent_fetch:
        workers = min(8, len(sources))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="rss-fetch") as pool:
            futures = {pool.submit(fetch_rss_feed, source["rss_url"], 8): source for source in sources}
            for future in as_completed(futures):
                source = futures[future]
                try:
                    fetched[source["id"]] = future.result()
                except Exception as exc:
                    _logger.warning("[poller] %s fetch failed: %s", source["name"], exc)
                    fetched[source["id"]] = None
    elif sources:
        # Cloudflare Python Workers do not provide Python worker threads.
        for source in sources:
            try:
                fetched[source["id"]] = fetch_rss_feed(source["rss_url"], 8)
            except Exception as exc:
                _logger.warning("[poller] %s fetch failed: %s", source["name"], exc)
                fetched[source["id"]] = None

    for source in sources:
        try:
            result = ingest_feed(
                source["id"], source["rss_url"], source["name"], job_id=job_id,
                feed_data=fetched.get(source["id"]), feed_fetched=True,
            )
            _logger.info(
                "[poller] %s: found=%d processed=%d errors=%d",
                source["name"],
                result.get("articles_found", 0),
                result.get("articles_processed", 0),
                result.get("errors", 0),
            )
        except Exception as exc:
            _logger.warning("[poller] %s failed: %s", source["name"], exc)

    if not run_maintenance:
        _logger.info("[poller] skipped slow content and summary maintenance in scheduled hot path")
        return

    try:
        filled = backfill_missing_content()
        if filled:
            _logger.info("[poller] content backfill filled %d stories", filled)
    except Exception as exc:
        _logger.warning("[poller] content backfill failed: %s", exc)

    try:
        with db_connection() as conn:
            # Previously approved rows without summaries must leave the public
            # feed until a real summary is generated.
            conn.execute(
                "UPDATE stories SET moderation_status = 'pending' "
                "WHERE moderation_status = 'approved' AND (summary_60 IS NULL OR trim(summary_60) = '')"
            )
            rows = conn.execute(
                "SELECT id, headline, content, source_name FROM stories "
                "WHERE moderation_status = 'pending' AND (summary_60 IS NULL OR trim(summary_60) = '') "
                "ORDER BY published_at DESC, id DESC LIMIT 50"
            ).fetchall()
        if not rows:
            return

        # Resolve missing article text outside any write transaction to avoid SQLite locking.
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
                    headline=headline,
                )
                # Empty means the publisher content is still insufficient.
                # Keep the story pending and retry on a later maintenance pass.
                if summary:
                    upsert_story_summary(conn, story_id, summary, summ)
                    if _auto_approve():
                        conn.execute(
                            "UPDATE stories SET moderation_status = 'approved' WHERE id = ?",
                            (story_id,),
                        )
                    stored += 1
            conn.commit()
        _logger.info("[poller] summarized %d stories", stored)
    except Exception as exc:
        _logger.warning("[poller] summarize failed: %s", exc)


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
