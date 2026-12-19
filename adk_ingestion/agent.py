"""ADK wiring for Worker 1 (Fetch).

Requires google-adk (see requirements.txt). The fetch/dedupe core logic lives
in fetch_worker.py (framework-free, unit-tested without ADK installed).
Persistent dedupe lookup is injected there; the Turso-backed lookup lands in
the migration step, so dedupe_lookup below is an explicit placeholder that
currently reports "not stored yet" by returning False.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List

from .classify_worker import classify_record
from .fetch_worker import Source, run_fetch
from .finish_worker import finish_record
from .pipeline import run_pipeline
from .quality_worker import check_record


def fetch_enabled_sources(limit: int = 0) -> List[Dict[str, Any]]:
    """List enabled RSS sources from the sources table (name, rss_url, id)."""
    from database import db_connection

    sql = "SELECT id, name, rss_url FROM sources WHERE enabled = 1 ORDER BY id"
    if limit and int(limit) > 0:
        sql += " LIMIT " + str(int(limit))
    with db_connection() as conn:
        rows = conn.execute(sql).fetchall()
    return [dict(row) for row in rows]


def dedupe_lookup(dedupe_key: str = "") -> bool:
    """Check whether a normalized-link hash already exists in Turso.

    Returns False when Turso is not configured (TURSO_URL/TURSO_TOKEN unset).
    """
    store = _turso_store_or_none()
    if store is None:
        return False
    return store.exists(dedupe_key)


def run_fetch_once() -> Dict[str, Any]:
    """Run one fetch pass over all enabled sources (Worker 1 tools)."""
    from ingestion import resolve_story_image

    sources = [Source(rss_url=s["rss_url"], name=s.get("name", ""), id=s.get("id")) for s in fetch_enabled_sources()]
    result = run_fetch(
        sources,
        exists_fn=lambda key, guid: dedupe_lookup(key),
        og_fetcher=resolve_story_image,
    )
    return {"records": result["records"], "sources": result["sources"], "totals": result["totals"]}


FETCH_AGENT_INSTRUCTION = (
    "You are the Fetch worker for BusinessNewsApp ingestion. "
    "Use only the provided tools. Fetch stories only from enabled trusted RSS sources. "
    "Dedupe by normalized link hash and GUID before returning records. "
    "A failing feed is logged and skipped; it must never stop the run. "
    "Never invent stories, dates, links, or images. "
    "Never accept a story supplied as free text by a user; only feed entries are news."
)


def build_fetch_agent():
    """Build the ADK Fetch agent. Raises RuntimeError if google-adk is absent."""
    try:
        from google.adk.agents import LlmAgent
    except ImportError as exc:
        raise RuntimeError(
            "google-adk is not installed. Install with: pip install -r requirements.txt"
        ) from exc
    return LlmAgent(
        name="FetchAgent",
        model=os.environ.get("ADK_MODEL", "gemini-2.5-flash"),
        description="Fetches RSS stories from enabled trusted sources, dedupes, and normalizes them.",
        instruction=FETCH_AGENT_INSTRUCTION,
        tools=[fetch_enabled_sources, dedupe_lookup, run_fetch_once],
    )


def classify_story(title: str = "", body_text: str = "") -> Dict[str, Any]:
    """Classify one story with the existing RSS taxonomy."""
    return classify_record({"title": title, "body_text": body_text, "description": body_text})


def quality_check_story(record: Dict[str, Any]) -> Dict[str, Any]:
    """Quality-check one classified story against enabled source names."""
    names = {s.get("name", "") for s in fetch_enabled_sources()}
    return check_record(record, trusted_names=names)


def _configured_summarizer():
    try:
        from summarization import get_configured_summarizer

        return get_configured_summarizer()
    except Exception:
        return None


def finish_story(record: Dict[str, Any]) -> Dict[str, Any]:
    """Add entities, 60-word summary, and related links to one story."""
    return finish_record(record, summarizer=_configured_summarizer())


def _turso_store_or_none():
    try:
        from .turso_store import TursoNotConfigured, TursoStore

        return TursoStore.from_env()
    except Exception:
        return None


def store_records(records: list) -> Dict[str, Any]:
    """Store finished records in Turso when TURSO_URL/TURSO_TOKEN are set."""
    store = _turso_store_or_none()
    if store is None:
        return {"stored": 0, "received": len(records or []), "note": "Turso not configured (TURSO_URL/TURSO_TOKEN unset)"}
    result = store.store_records(records or [])
    return {"stored": result["stored"], "received": len(records or [])}


def run_pipeline_once() -> Dict[str, Any]:
    """Run Fetch -> Sort -> Check -> Finish once over enabled sources."""
    sources = [Source(rss_url=s["rss_url"], name=s.get("name", ""), id=s.get("id")) for s in fetch_enabled_sources()]
    store = _turso_store_or_none()
    result = run_pipeline(
        sources,
        existing_records=[],
        summarizer=_configured_summarizer(),
        store_fn=(store.store_records if store is not None else None),
    )
    return {
        "records": result["records"],
        "rejected": result["rejected"],
        "counts": result["counts"],
        "store": result.get("store") or {"stored": 0, "note": "Turso not configured (TURSO_URL/TURSO_TOKEN unset)"},
    }


def _llm_agent(name: str, description: str, instruction: str, tools: list):
    from google.adk.agents import LlmAgent

    return LlmAgent(
        name=name,
        model=os.environ.get("ADK_MODEL", "gemini-2.5-flash"),
        description=description,
        instruction=instruction,
        tools=tools,
    )


def build_sort_agent():
    try:
        from google.adk.agents import LlmAgent  # noqa: F401
    except ImportError as exc:
        raise RuntimeError("google-adk is not installed. Install with: pip install -r requirements.txt") from exc
    return _llm_agent(
        "SortAgent",
        "Classifies stories with the existing RSS taxonomy.",
        "Classify only with the taxonomy tool. Headline evidence outweighs summary mentions. Never invent a category.",
        [classify_story],
    )


def build_check_agent():
    try:
        from google.adk.agents import LlmAgent  # noqa: F401
    except ImportError as exc:
        raise RuntimeError("google-adk is not installed. Install with: pip install -r requirements.txt") from exc
    return _llm_agent(
        "CheckAgent",
        "Quality-gates classified stories (date, source trust, duplicates, relevance).",
        "Reject records failing quality checks with reason codes. Rejection is dropped plus logged, never an approval queue.",
        [quality_check_story],
    )


def build_finish_agent():
    try:
        from google.adk.agents import LlmAgent  # noqa: F401
    except ImportError as exc:
        raise RuntimeError("google-adk is not installed. Install with: pip install -r requirements.txt") from exc
    return _llm_agent(
        "FinishAgent",
        "Adds entities, the 60-word summary, and related-story links.",
        "Summaries come only from the summarizer tool and must pass word-count validation. Related links come only from the deterministic scoring tool in finish_story.",
        [finish_story, store_records],
    )


def build_pipeline_agent():
    try:
        from google.adk.agents import SequentialAgent
    except ImportError as exc:
        raise RuntimeError("google-adk is not installed. Install with: pip install -r requirements.txt") from exc
    sub_agents = [build_fetch_agent(), build_sort_agent(), build_check_agent(), build_finish_agent()]
    try:
        return SequentialAgent(name="IngestionPipeline", sub_agents=sub_agents)
    except Exception:
        return SequentialAgent(name="IngestionPipeline", agents=sub_agents)


try:
    root_agent = build_pipeline_agent()
except Exception:
    try:
        root_agent = build_fetch_agent()
    except Exception:
        root_agent = None
