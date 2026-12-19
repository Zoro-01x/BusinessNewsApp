"""Worker 2 (Sort/classify) core logic. Framework-free; ADK tools wrap this."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List

_BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from rss_taxonomy import classify_rss  # noqa: E402


def _impact_keywords(title: str, description: str) -> List[str]:
    try:
        from ingestion import classify_impact_dimensions

        return list(classify_impact_dimensions(title, description))
    except Exception:
        return []


def classify_record(
    record: Dict[str, Any],
    classify_fn: Callable[[str, str], Dict[str, Any]] = classify_rss,
) -> Dict[str, Any]:
    """Return a copy of the record enriched with taxonomy classification."""
    title = str(record.get("title") or "")
    description = str(record.get("description") or record.get("body_text") or "")
    try:
        result = classify_fn(title, description) or {}
    except Exception:
        result = {}
    out = dict(record)
    out["category"] = result.get("category", "Uncategorized")
    out["subcategory"] = result.get("subcategory", "Uncategorized")
    out["category_slug"] = result.get("category_slug", "uncategorized")
    out["subcategory_slug"] = result.get("subcategory_slug", "uncategorized")
    out["classify_score"] = result.get("score", 0)
    keywords = _impact_keywords(title, description)
    out["keywords"] = keywords
    out["impact_tags"] = keywords
    return out


def classify_records(
    records: Iterable[Dict[str, Any]],
    classify_fn: Callable[[str, str], Dict[str, Any]] = classify_rss,
) -> List[Dict[str, Any]]:
    return [classify_record(r, classify_fn=classify_fn) for r in records]
