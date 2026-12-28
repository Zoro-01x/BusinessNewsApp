"""Worker 1 (Fetch) core logic for the ADK ingestion pipeline.

Framework-free on purpose: the ADK agent in agent.py wraps these functions
as tools. Reuses the existing backend ingestion helpers (link normalization,
link hashing, date parsing, image resolution) so behaviour matches the
current poller. Storage is injected via ``exists_fn`` (Turso lookup lands in
the migration step); this module never writes to a database itself.
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

_BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from ingestion import (  # noqa: E402
    extract_image_url,
    fetch_rss_feed,
    normalize_link,
    normalized_link_hash,
    parse_published_date,
    resolve_story_image,
)


@dataclass
class Source:
    rss_url: str
    name: str = ""
    id: Optional[int] = None


def _get(source: Any, key: str, default: Any = None) -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _entries_of(feed: Any) -> List[Any]:
    entries = getattr(feed, "entries", None)
    if entries is None and isinstance(feed, dict):
        entries = feed.get("entries", [])
    return list(entries or [])


def normalize_entry(
    entry: Any,
    source: Any,
    og_fetcher: Optional[Callable[[Any, str], Tuple[str, str, str]]] = None,
    body_fetcher: Optional[Callable[[Any, str, str], str]] = None,
) -> Optional[Dict[str, Any]]:
    """Normalize one feed entry to a raw StoryRecord, or None if incomplete."""
    title = str(entry.get("title") or "").strip()
    link = str(entry.get("link") or "").strip()
    if not title or not link:
        return None
    description = str(entry.get("summary") or entry.get("description") or "").strip()
    if og_fetcher is not None:
        image_url, image_source, image_fetched_at = og_fetcher(entry, link)
    else:
        rss_image = extract_image_url(entry)
        if rss_image:
            image_url, image_source, image_fetched_at = resolve_story_image(entry, link)
        else:
            image_url, image_source, image_fetched_at = ("", "none", "")
    body = body_fetcher(entry, link, description) if body_fetcher else description
    return {
        "guid": str(entry.get("id") or entry.get("guid") or link).strip(),
        "dedupe_key": normalized_link_hash(link),
        "link": normalize_link(link),
        "source_url": link,
        "source_name": _get(source, "name", "") or "",
        "source_id": _get(source, "id"),
        "title": title,
        "body_text": body,
        "description": description,
        "published_at": parse_published_date(entry),
        "author": str(entry.get("author") or ""),
        "image_url": image_url,
        "image_source": image_source,
        "image_fetched_at": image_fetched_at,
    }


def fetch_feed_with_retries(
    rss_url: str,
    fetch_fn: Callable[[str], Any],
    attempts: int = 3,
    sleep_fn: Callable[[float], None] = time.sleep,
    delays: Tuple[float, ...] = (0.5, 1.5),
) -> Tuple[Optional[Any], int, str]:
    """Fetch one feed with retries. Returns (feed_or_None, attempts_used, error)."""
    last_error = ""
    for attempt in range(1, max(1, attempts) + 1):
        try:
            feed = fetch_fn(rss_url)
        except Exception as exc:  # one bad feed must never kill the run
            feed = None
            last_error = str(exc)
        if feed:
            return feed, attempt, ""
        if attempt < attempts:
            sleep_fn(delays[min(attempt - 1, len(delays) - 1)] if delays else 0)
    return None, max(1, attempts), last_error or "fetch returned no feed"


def run_fetch(
    sources: Iterable[Any],
    exists_fn: Optional[Callable[[str, str], bool]] = None,
    fetch_fn: Optional[Callable[[str], Any]] = None,
    og_fetcher: Optional[Callable[[Any, str], Tuple[str, str, str]]] = None,
    body_fetcher: Optional[Callable[[Any, str, str], str]] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    max_attempts: int = 3,
) -> Dict[str, Any]:
    """Run one fetch pass over all sources.

    Every source is attempted. Failures are recorded per source and never
    abort the pass. Duplicates are detected by normalized-link hash and by
    GUID, against both this run's earlier records and ``exists_fn`` (the
    persistent store lookup, injected by the caller).
    """
    fetch_fn = fetch_fn or fetch_rss_feed
    records: List[Dict[str, Any]] = []
    seen_keys = set()
    seen_guids = set()
    per_source: List[Dict[str, Any]] = []

    for source in sources:
        rss_url = _get(source, "rss_url", "") or ""
        result: Dict[str, Any] = {
            "source_name": _get(source, "name", "") or "",
            "source_id": _get(source, "id"),
            "rss_url": rss_url,
            "attempted": True,
            "found": 0,
            "new": 0,
            "duplicates": 0,
            "errors": 0,
            "error": "",
            "attempts": 0,
        }
        feed, used_attempts, error = fetch_feed_with_retries(
            rss_url, fetch_fn, attempts=max_attempts, sleep_fn=sleep_fn
        )
        result["attempts"] = used_attempts
        if not feed:
            result["errors"] = 1
            result["error"] = error
            per_source.append(result)
            continue

        entries = _entries_of(feed)
        result["found"] = len(entries)
        for entry in entries:
            try:
                record = normalize_entry(entry, source, og_fetcher=og_fetcher, body_fetcher=body_fetcher)
            except Exception:
                result["errors"] += 1
                continue
            if record is None:
                continue
            if (
                record["dedupe_key"] in seen_keys
                or record["guid"] in seen_guids
                or (exists_fn is not None and exists_fn(record["dedupe_key"], record["guid"]))
            ):
                result["duplicates"] += 1
                continue
            seen_keys.add(record["dedupe_key"])
            seen_guids.add(record["guid"])
            records.append(record)
            result["new"] += 1
        per_source.append(result)

    totals = {
        "sources_attempted": len(per_source),
        "found": sum(r["found"] for r in per_source),
        "new": sum(r["new"] for r in per_source),
        "duplicates": sum(r["duplicates"] for r in per_source),
        "errors": sum(r["errors"] for r in per_source),
    }
    return {"records": records, "sources": per_source, "totals": totals}
