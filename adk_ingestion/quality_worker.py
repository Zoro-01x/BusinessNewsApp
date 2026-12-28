"""Worker 3 (Check/quality) core logic. Framework-free; ADK tools wrap this.

Rejection is a dropped record plus reason codes in a log-friendly verdict.
There is deliberately no approval queue and no manual path back in.
"""

from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

_BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from ingestion import IMPACT_DIMENSION_KEYWORDS, _keyword_matches, is_deal_story  # noqa: E402

DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

BUSINESS_CATEGORY_SLUGS = frozenset({
    "business-economy",
    "markets-finance",
    "technology",
    "india-national",
    "politics-governance",
    "world-international",
})


def normalized_title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(title or "").lower()).strip()


def _has_impact_keyword(record: Dict[str, Any]) -> bool:
    text = (str(record.get("title") or "") + " " + str(record.get("body_text") or record.get("description") or "")).lower()
    for keywords in IMPACT_DIMENSION_KEYWORDS.values():
        for kw in keywords:
            try:
                if _keyword_matches(text, kw):
                    return True
            except Exception:
                if kw.lower() in text:
                    return True
    return False


def check_record(
    record: Dict[str, Any],
    trusted_names: Optional[Set[str]] = None,
    existing_keys: frozenset = frozenset(),
    existing_title_keys: frozenset = frozenset(),
    business_slugs: frozenset = BUSINESS_CATEGORY_SLUGS,
) -> Dict[str, Any]:
    """Return {'passed': bool, 'reasons': [...]} for one classified record."""
    reasons: List[str] = []

    published = str(record.get("published_at") or "")
    try:
        datetime.strptime(published, DATE_FORMAT)
    except (TypeError, ValueError):
        reasons.append("invalid_date")

    if trusted_names is not None and str(record.get("source_name") or "") not in trusted_names:
        reasons.append("untrusted_source")

    if record.get("dedupe_key") and record.get("dedupe_key") in existing_keys:
        reasons.append("duplicate_key")

    title_key = normalized_title_key(str(record.get("title") or ""))
    if title_key and title_key in existing_title_keys:
        reasons.append("near_duplicate_title")

    body = str(record.get("body_text") or record.get("description") or "")
    try:
        if is_deal_story(str(record.get("title") or ""), body):
            reasons.append("deal_story")
    except Exception:
        pass

    category_slug = str(record.get("category_slug") or "")
    if category_slug not in business_slugs and not _has_impact_keyword(record):
        reasons.append("not_business_relevant")

    return {"passed": not reasons, "reasons": reasons}


def gate_records(
    records: Iterable[Dict[str, Any]],
    trusted_names: Optional[Set[str]] = None,
    existing_records: Iterable[Dict[str, Any]] = (),
    business_slugs: frozenset = BUSINESS_CATEGORY_SLUGS,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Split records into (passed, rejected[{record, reasons}])."""
    existing = list(existing_records)
    existing_keys = frozenset(str(r.get("dedupe_key")) for r in existing if r.get("dedupe_key"))
    existing_title_keys = frozenset(
        normalized_title_key(str(r.get("title") or "")) for r in existing if r.get("title")
    )
    passed: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    for record in records:
        verdict = check_record(
            record,
            trusted_names=trusted_names,
            existing_keys=existing_keys,
            existing_title_keys=existing_title_keys,
            business_slugs=business_slugs,
        )
        if verdict["passed"]:
            passed.append(record)
        else:
            rejected.append({"record": record, "reasons": verdict["reasons"]})
    return passed, rejected
