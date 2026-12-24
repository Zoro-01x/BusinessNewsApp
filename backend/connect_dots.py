"""Multi-story 'Connect the Dots' analysis for BusinessNewsApp.

Accepts a list of story IDs and produces a 5-layer analysis:
  1. Evidence      — what is proven in the stories (FACT)
  2. Intent        — why it likely happened (INTERPRETATION)
  3. Impact        — which impact dimensions could be affected
  4. Possibilities — 2-3 scenarios that could unfold
  5. Chances       — probability for each scenario + 1-line reason

Every claim cites the source stories. No forced connections: stories
with no evidence link are listed as "Unconnected — not forced".
"""

import json
import os
import re
import sys
from typing import Any, Dict, List

sys.path.insert(0, os.path.dirname(__file__))

from database import db_connection
from ingestion import ensure_story_content

_STOP_WORDS = {
    "that", "this", "with", "from", "have", "been", "were", "will", "said",
    "their", "which", "about", "could", "would", "should", "more", "than",
    "also", "into", "over", "such", "some", "other", "these", "those",
}


class ConnectDotsError(Exception):
    """Raised when a valid connect-the-dots analysis cannot be produced."""


class StoriesNotFoundError(ConnectDotsError):
    """Raised when one or more requested stories do not exist."""


def _sentences(text: str) -> List[str]:
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if not cleaned:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", cleaned)
    return [p.strip() for p in parts if len(p.strip()) >= 20]


def _shared_keywords(stories: List[Dict[str, Any]]) -> List[str]:
    """Find keywords that appear in 2+ stories (evidence of connection)."""
    word_sets = [
        set(re.findall(r"[a-z]{4,}", f"{s['headline']} {s['article_text']}".lower()))
        for s in stories
    ]
    shared = set()
    for i in range(len(word_sets)):
        for j in range(i + 1, len(word_sets)):
            shared |= word_sets[i] & word_sets[j]
    return sorted(shared - _STOP_WORDS)[:20]


def _cluster_stories(stories: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Group stories into 2-3 clusters by shared impact dimensions."""
    if len(stories) <= 3:
        return [stories]

    clusters: Dict[str, List[Dict[str, Any]]] = {}
    for s in stories:
        tags = s.get("impact_tags", [])
        key = tags[0] if tags else "general"
        clusters.setdefault(key, []).append(s)

    result = list(clusters.values())
    if len(result) > 3:
        result.sort(key=len, reverse=True)
        merged = result[:3]
        for small in result[3:]:
            merged[-1].extend(small)
        result = merged

    return result


def _find_outliers(stories: List[Dict[str, Any]], clusters: List[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Find stories with no shared keyword evidence connection to other clusters."""
    outliers = []
    for cluster in clusters:
        if len(cluster) == 1:
            story = cluster[0]
            others = [x for c in clusters if c is not cluster for x in c]
            if not _shared_keywords([story] + others):
                outliers.append(story)
    return outliers


def _mock_connect_dots(stories: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Build a deterministic, evidence-grounded multi-story analysis."""
    shared = _shared_keywords(stories)

    all_sentences = []
    for s in stories:
        for sent in _sentences(s["article_text"]):
            all_sentences.append((s, sent))

    evidence_items = []
    used_pairs = set()
    for i, (s1, sent1) in enumerate(all_sentences):
        for j, (s2, sent2) in enumerate(all_sentences):
            if i >= j or s1["id"] == s2["id"]:
                continue
            words1 = set(re.findall(r"[a-z]{4,}", sent1.lower()))
            words2 = set(re.findall(r"[a-z]{4,}", sent2.lower()))
            overlap = (words1 & words2) - _STOP_WORDS
            if len(overlap) >= 2:
                pair_key = (s1["id"], s2["id"], frozenset(overlap))
                if pair_key not in used_pairs:
                    used_pairs.add(pair_key)
                    evidence_items.append({
                        "text": f"Both stories reference: {', '.join(sorted(overlap)[:5])}",
                        "sources": [s1["id"], s2["id"]],
                    })
    evidence_items = evidence_items[:8]

    intent_items = []
    if shared:
        intent_items.append({
            "text": (
                f"Multiple stories converge on themes: {', '.join(shared[:5])}. "
                "This suggests a common underlying driver rather than isolated events."
            ),
            "sources": [s["id"] for s in stories[:3]],
            "confidence": "Medium",
        })

    all_impacts = {tag for s in stories for tag in s.get("impact_tags", [])}
    impact_items = []
    for tag in sorted(all_impacts):
        matching = [s["id"] for s in stories if tag in s.get("impact_tags", [])]
        if matching:
            impact_items.append({
                "dimension": tag,
                "text": f"Stories {', '.join(str(x) for x in matching)} could affect {tag}.",
                "sources": matching,
            })

    # Scenarios require an explicit cross-story evidence link. Story count
    # alone is not evidence of a connection.
    possibilities = []
    if evidence_items and len(stories) >= 2:
        possibilities.append({
            "text": (
                "If the trend in the connected stories continues, affected sectors may see "
                "increased pressure on margins and operations."
            ),
            "sources": [s["id"] for s in stories[:2]],
        })
        if len(stories) >= 3:
            possibilities.append({
                "text": (
                    "A secondary effect could emerge where downstream businesses adjust "
                    "their strategies in response to the primary developments."
                ),
                "sources": [s["id"] for s in stories[1:3]],
            })

    chances = []
    for i, poss in enumerate(possibilities):
        conf = "Medium" if i == 0 else "Low"
        chances.append({
            "text": f"Evidence-based likelihood: {conf.lower()} — qualitative assessment only; no numeric probability is established.",
            "sources": poss["sources"],
            "confidence": conf,
        })

    clusters = None
    outliers: List[Dict[str, Any]] = []
    if len(stories) >= 4:
        clusters = _cluster_stories(stories)
        outliers = _find_outliers(stories, clusters)

    connected_ids = {sid for ev in evidence_items for sid in ev["sources"]}
    if clusters:
        unconnected = sorted({s["id"] for s in outliers} | {s["id"] for s in stories if s["id"] not in connected_ids})
    else:
        unconnected = [s["id"] for s in stories if s["id"] not in connected_ids]

    result: Dict[str, Any] = {
        "analysis_id": None,
        "story_ids": [s["id"] for s in stories],
        "story_count": len(stories),
        "clusters": None,
        "evidence": evidence_items,
        "intent": intent_items,
        "impact": impact_items,
        "possibilities": possibilities,
        "chances": chances,
        "unconnected": unconnected,
        "strategic_lens": {
            "so_what": "These stories signal a potential shift in the business landscape.",
            "who_is_affected": "Founders, Investors, Operators",
        },
        "created_at": None,
        "version": 1,
    }

    if clusters:
        result["clusters"] = [
            {"label": f"Cluster {i + 1}", "story_ids": [s["id"] for s in c]}
            for i, c in enumerate(clusters)
        ]

    return result


def connect_dots(story_ids: List[int]) -> Dict[str, Any]:
    """Generate a multi-story 'Connect the Dots' analysis."""
    if not story_ids or len(story_ids) < 2:
        raise ConnectDotsError("At least 2 story IDs are required")

    # Deduplicate while preserving requested order
    ordered_ids = list(dict.fromkeys(story_ids))
    if len(ordered_ids) < 2:
        raise ConnectDotsError("At least 2 distinct story IDs are required")

    story_rows: List[Dict[str, Any]] = []
    missing_content_ids: List[int] = []

    with db_connection() as conn:
        for sid in ordered_ids:
            row = conn.execute(
                "SELECT id, headline, source_url, source_name, content, impact_tags "
                "FROM stories WHERE id = ?",
                (sid,),
            ).fetchone()
            if not row:
                raise StoriesNotFoundError(f"Story {sid} not found")
            if not (row["content"] or "").strip():
                missing_content_ids.append(sid)
            story_rows.append(dict(row))

    # Fetch missing content outside any open DB connection to prevent SQLite locking.
    fetched_content: Dict[int, str] = {}
    for sid in missing_content_ids:
        fetched_content[sid] = ensure_story_content(sid).strip()

    stories: List[Dict[str, Any]] = []
    for row in story_rows:
        sid = row["id"]
        article_text = (row["content"] or "").strip() or fetched_content.get(sid, "")
        if not article_text:
            raise ConnectDotsError(f"Story {sid} has no article text available")

        try:
            impact_tags = json.loads(row["impact_tags"] or "[]")
        except (json.JSONDecodeError, TypeError):
            impact_tags = []

        stories.append({
            "id": sid,
            "headline": row["headline"] or "",
            "source_url": row["source_url"] or "",
            "source_name": row["source_name"] or "",
            "article_text": article_text[:5000],
            "impact_tags": impact_tags,
        })

    result = _mock_connect_dots(stories)
    sorted_ids_json = json.dumps(sorted(ordered_ids))

    with db_connection() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            version_row = conn.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 AS next_version "
                "FROM analyses WHERE story_ids = ?",
                (sorted_ids_json,),
            ).fetchone()
            version = version_row["next_version"]
            cursor = conn.execute(
                "INSERT INTO analyses "
                "(story_id, story_ids, dots_json, strategic_lens, sources_json, version) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    ordered_ids[0],
                    sorted_ids_json,
                    json.dumps({
                        "evidence": result["evidence"],
                        "intent": result["intent"],
                        "impact": result["impact"],
                        "possibilities": result["possibilities"],
                        "chances": result["chances"],
                        "unconnected": result["unconnected"],
                        "clusters": result["clusters"],
                    }, ensure_ascii=False),
                    json.dumps(result["strategic_lens"], ensure_ascii=False),
                    json.dumps([s["source_url"] for s in stories], ensure_ascii=False),
                    version,
                ),
            )
            analysis_id = cursor.lastrowid
            created_at_row = conn.execute(
                "SELECT created_at FROM analyses WHERE id = ?",
                (analysis_id,),
            ).fetchone()
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    result["analysis_id"] = analysis_id
    result["created_at"] = created_at_row["created_at"]
    result["version"] = version
    return result
