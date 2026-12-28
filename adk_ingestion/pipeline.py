"""Orchestration: Fetch -> Sort -> Check -> Finish (framework-free core).

Storage is injected by the caller (``store_fn``); the Turso-backed store lands
in the migration step. This module itself never writes to a database.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Dict, Iterable, Optional

from .classify_worker import classify_records
from .fetch_worker import run_fetch
from .finish_worker import DEFAULT_ENTITIES, finish_records
from .quality_worker import gate_records


def _source_name(source: Any) -> str:
    if isinstance(source, dict):
        return str(source.get("name") or "")
    return str(getattr(source, "name", "") or "")


def run_pipeline(
    sources: Iterable[Any],
    existing_records: Iterable[Dict[str, Any]] = (),
    fetch_fn: Optional[Callable[[str], Any]] = None,
    og_fetcher: Optional[Callable[[Any, str], Any]] = None,
    body_fetcher: Optional[Callable[[Any, str, str], str]] = None,
    summarizer: Any = None,
    entity_list: Iterable[str] = DEFAULT_ENTITIES,
    trusted_names: Optional[set] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    max_attempts: int = 3,
    store_fn: Optional[Callable[[list], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    sources = list(sources)
    existing = list(existing_records)
    existing_keys = {str(r.get("dedupe_key")) for r in existing if r.get("dedupe_key")}

    fetch_result = run_fetch(
        sources,
        exists_fn=lambda key, guid: key in existing_keys,
        fetch_fn=fetch_fn,
        og_fetcher=og_fetcher,
        body_fetcher=body_fetcher,
        sleep_fn=sleep_fn,
        max_attempts=max_attempts,
    )

    classified = classify_records(fetch_result["records"])

    if trusted_names is None:
        trusted_names = {_source_name(s) for s in sources}
    passed, rejected = gate_records(classified, trusted_names=trusted_names, existing_records=existing)

    finished = finish_records(passed, corpus=existing, summarizer=summarizer, entity_list=entity_list)

    store_result = store_fn(finished) if store_fn is not None else None

    return {
        "records": finished,
        "store": store_result,
        "rejected": rejected,
        "fetch": fetch_result,
        "counts": {
            "fetched_new": fetch_result["totals"]["new"],
            "duplicates": fetch_result["totals"]["duplicates"],
            "passed_quality": len(passed),
            "rejected_quality": len(rejected),
            "finished": len(finished),
        },
    }
