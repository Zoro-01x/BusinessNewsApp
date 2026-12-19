"""Worker 4 (Finish) core logic: 60-word summary + related-story scoring.

Framework-free; ADK tools wrap this. Related scoring is deterministic and
implements the approved Feature 2 table exactly (threshold >= 40, max 5).
This worker does NOT create user Notes (those stay in the browser).
"""

from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

_BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from summarization import SUMMARY_MAX_WORDS, validate_summary_word_count  # noqa: E402

DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

DEFAULT_ENTITIES = [
    "RBI", "Reliance", "Adani", "Tata", "Infosys", "TCS", "HDFC Bank",
    "State Bank of India", "SBI", "SEBI", "NSE", "BSE", "Sensex", "Nifty",
]

# Small explicit cause -> effect keyword pairs (symmetric matching).
CAUSE_EFFECT_PAIRS = frozenset({
    frozenset({"crude-oil", "transport-cost"}),
    frozenset({"repo-rate", "emi"}),
    frozenset({"repo-rate", "home-loan"}),
    frozenset({"interest-rate", "inflation"}),
    frozenset({"crude-oil", "inflation"}),
})


def extract_entities(text: str, known_entities: Iterable[str] = DEFAULT_ENTITIES) -> List[str]:
    found = []
    lowered = str(text or "").lower()
    for entity in known_entities:
        name = str(entity or "").strip()
        if not name:
            continue
        if re.search(r"\b" + re.escape(name.lower()) + r"\b", lowered):
            found.append(name.lower())
    return sorted(set(found))


def thread_key(record: Dict[str, Any]) -> str:
    entities = [str(e).lower() for e in (record.get("entities") or [])]
    keywords = [str(k).lower() for k in (record.get("keywords") or record.get("impact_tags") or [])]
    if entities and keywords:
        return sorted(entities)[0] + "|" + sorted(keywords)[0]
    return ""


def _parse_date(value: Any) -> Optional[datetime]:
    try:
        return datetime.strptime(str(value or ""), DATE_FORMAT)
    except (TypeError, ValueError):
        return None


def score_related_detailed(candidate: Dict[str, Any], other: Dict[str, Any]) -> Tuple[int, Dict[str, int]]:
    breakdown: Dict[str, int] = {
        "entity": 0, "keyword": 0, "cause_effect": 0, "thread": 0,
        "category": 0, "country": 0, "recency": 0,
    }
    cand_entities = {str(e).lower() for e in (candidate.get("entities") or [])}
    other_entities = {str(e).lower() for e in (other.get("entities") or [])}
    if cand_entities & other_entities:
        breakdown["entity"] = 50

    cand_kw = {str(k).lower() for k in (candidate.get("keywords") or candidate.get("impact_tags") or [])}
    other_kw = {str(k).lower() for k in (other.get("keywords") or other.get("impact_tags") or [])}
    if cand_kw & other_kw:
        breakdown["keyword"] = 30

    for a in cand_kw:
        for b in other_kw:
            if a != b and frozenset({a, b}) in CAUSE_EFFECT_PAIRS:
                breakdown["cause_effect"] = 25
                break
        if breakdown["cause_effect"]:
            break

    cand_thread = str(candidate.get("thread_key") or thread_key(candidate))
    other_thread = str(other.get("thread_key") or thread_key(other))
    if cand_thread and cand_thread == other_thread:
        breakdown["thread"] = 20

    cand_cat = str(candidate.get("category_slug") or "")
    if cand_cat and cand_cat == str(other.get("category_slug") or ""):
        breakdown["category"] = 10

    cand_country = str(candidate.get("country") or "")
    if cand_country and cand_country == str(other.get("country") or ""):
        breakdown["country"] = 5

    d1 = _parse_date(candidate.get("published_at"))
    d2 = _parse_date(other.get("published_at"))
    if d1 and d2:
        days = abs((d1 - d2).days)
        if days <= 7:
            breakdown["recency"] = 10
        elif days <= 30:
            breakdown["recency"] = 3

    return sum(breakdown.values()), breakdown


def score_related(candidate: Dict[str, Any], other: Dict[str, Any]) -> int:
    return score_related_detailed(candidate, other)[0]


def related_stories(
    record: Dict[str, Any],
    corpus: Iterable[Dict[str, Any]],
    limit: int = 5,
    min_score: int = 40,
) -> List[Dict[str, Any]]:
    scored = []
    for other in corpus:
        if other.get("dedupe_key") and other.get("dedupe_key") == record.get("dedupe_key"):
            continue
        score, breakdown = score_related_detailed(record, other)
        if score < min_score:
            continue
        scored.append((score, breakdown, other))
    scored.sort(key=lambda item: (-item[0], str(item[2].get("published_at") or ""), str(item[2].get("dedupe_key") or "")), reverse=False)
    # Newest first on tie: re-sort published descending within equal scores.
    scored.sort(key=lambda item: str(item[2].get("published_at") or ""), reverse=True)
    scored.sort(key=lambda item: -item[0])
    return [
        {
            "dedupe_key": other.get("dedupe_key", ""),
            "title": other.get("title", ""),
            "summary_60": other.get("summary_60", ""),
            "published_at": other.get("published_at", ""),
            "score": score,
            "breakdown": breakdown,
        }
        for score, breakdown, other in scored[:limit]
    ]


def _run_summarizer(summarizer: Any, title: str, body: str, source_name: str) -> str:
    if hasattr(summarizer, "summarize"):
        return str(summarizer.summarize(title, body, source_name) or "")
    return str(summarizer(title, body, source_name) or "")


def finish_record(
    record: Dict[str, Any],
    corpus: Iterable[Dict[str, Any]] = (),
    summarizer: Any = None,
    entity_list: Iterable[str] = DEFAULT_ENTITIES,
    max_words: int = SUMMARY_MAX_WORDS,
) -> Dict[str, Any]:
    """Enrich a quality-passed record with entities, summary_60, related links."""
    out = dict(record)
    text = str(out.get("title") or "") + " " + str(out.get("body_text") or out.get("description") or "")
    if not out.get("entities"):
        out["entities"] = extract_entities(text, entity_list)
    out["thread_key"] = thread_key(out)

    body = str(out.get("body_text") or out.get("description") or "")
    if summarizer is not None:
        raw = _run_summarizer(summarizer, str(out.get("title") or ""), body, str(out.get("source_name") or ""))
    else:
        raw = body
    out["summary_60"] = validate_summary_word_count(raw, max_words=max_words).strip()
    out["related_links"] = related_stories(out, corpus)
    return out


def finish_records(
    records: Iterable[Dict[str, Any]],
    corpus: Iterable[Dict[str, Any]] = (),
    summarizer: Any = None,
    entity_list: Iterable[str] = DEFAULT_ENTITIES,
) -> List[Dict[str, Any]]:
    return [finish_record(r, corpus=corpus, summarizer=summarizer, entity_list=entity_list) for r in records]
