"""Stateless, evidence-gated Matchmaker for Wordds.

The database owns all persistent index and connection notes. This module holds
no cross-story state: every call loads the current story and the persisted
index, makes one bounded Workers AI request, validates evidence, writes notes,
and returns.
"""
import json
import logging
import os
import re
from datetime import datetime, timezone
from urllib.parse import quote

import requests

from business_relevance import is_business_relevant
from config import get_section
from text_cleaning import summary_gate_reason

_logger = logging.getLogger("businessnewsapp.matchmaker")


class MatchmakerQuotaExhausted(RuntimeError):
    """Workers AI daily free neuron allocation exhausted (HTTP 429, code 4006)."""

DEFAULT_MODEL = "@cf/zai-org/glm-4.7-flash"
MAX_CANDIDATES = 80
# Token diet (Batch 2): the model only ever sees the strongest
# PROMPT_CANDIDATE_LIMIT candidates, each with a teaser-length summary and
# trimmed index note. The 50-row fetch above stays as the pre-filter pool.
PROMPT_CANDIDATE_LIMIT = 12
CANDIDATE_TEASER_CHARS = 160
REQUEST_TIMEOUT_SECONDS = 20

SCHEMA_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS story_index_notes (
        story_id INTEGER PRIMARY KEY,
        status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'complete')),
        publish_after_matchmaker INTEGER NOT NULL DEFAULT 0,
        force_changed TEXT,
        directly_affected TEXT,
        unstated_affected TEXT,
        founder_decision_touched TEXT,
        hedge_level TEXT,
        note_date TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (story_id) REFERENCES stories(id)
    )""",
    """CREATE TABLE IF NOT EXISTS story_connections (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        from_story_id INTEGER NOT NULL,
        to_story_id INTEGER NOT NULL,
        why_it_matters_hook TEXT NOT NULL,
        shared_force TEXT NOT NULL,
        relationship_type TEXT NOT NULL CHECK (relationship_type IN ('stated', 'implied', 'possible')),
        evidence_from_story TEXT NOT NULL,
        evidence_to_story TEXT NOT NULL,
        founder_decision_touched TEXT NOT NULL,
        hedge_level TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (from_story_id, to_story_id),
        FOREIGN KEY (from_story_id) REFERENCES stories(id),
        FOREIGN KEY (to_story_id) REFERENCES stories(id)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_story_index_notes_status_date ON story_index_notes(status, note_date DESC, story_id DESC)",
    "CREATE INDEX IF NOT EXISTS idx_story_connections_to_story ON story_connections(to_story_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_story_connections_from_story ON story_connections(from_story_id, created_at DESC)",
)

SYSTEM_PROMPT = """You are Wordds Matchmaker. You are stateless: the site's database is your only memory.
Create a compact index note for the new story, then identify only defensible connections to
stories in the supplied site index.

Reason through the affected layer: who or what could be affected next even when not named
in the story, through money, customers, rules, supply, attention, or competition. This is
causal/business judgment, not keyword or named-entity matching. Shared words or entities
alone are never a connection.

A connection is allowed only when:
1. There is specific evidence in BOTH stories. Return short verbatim evidence excerpts.
2. The shared force and a concrete founder/operator decision touched are identified.
3. The relationship is stated, implied, or possible. Use 'possible' for a plausible but
   uncertain downstream effect; do not promote uncertainty into fact.
4. The why-it-matters hook is accurate and not clickbait. Never turn may/might/could into will.
5. If either story lacks evidence, return no connection for that pair.
6. One connection per underlying event: never link to two stories reporting the same
   event, announcement, or development, and never repeat the same hook. A connection
   needs a concrete causal/business path (supply chain, margin, policy, competitor,
   or sector impact); a loose keyword match or single shared entity is not enough.

Return JSON only, with exactly this shape:
{
  "index_note": {
    "force_changed": "short factual description",
    "directly_affected": ["..."],
    "unstated_affected": ["..."],
    "founder_decision_touched": "specific decision or 'No clear decision identified'",
    "hedge_level": "stated|implied|possible"
  },
  "connections": [
    {
      "to_story_id": 123,
      "why_it_matters_hook": "one accurate sentence",
      "shared_force": "specific shared force",
      "relationship_type": "stated|implied|possible",
      "evidence_from_story": "verbatim excerpt from the new story",
      "evidence_to_story": "verbatim excerpt from the indexed story",
      "founder_decision_touched": "specific decision affected",
      "hedge_level": "stated|implied|possible"
    }
  ]
}

Do not return chain-of-thought, rejected candidates, or explanations outside the JSON.
An empty connections array is correct when evidence is insufficient.
"""

def ensure_matchmaker_schema(conn):
    """Apply the additive Matchmaker schema idempotently."""
    for statement in SCHEMA_STATEMENTS:
        conn.execute(statement)
    conn.commit()


def _normalise_quote(value):
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").casefold()))


def _quote_supported(quote, source):
    needle = _normalise_quote(quote)
    haystack = _normalise_quote(source)
    return bool(needle and len(needle.split()) >= 5 and needle in haystack)


def _parse_json_response(raw):
    value = str(raw or "").strip()
    value = re.sub(r"^\`\`\`(?:json)?\s*|\s*\`\`\`$", "", value, flags=re.I)
    parsed = json.loads(value)
    if not isinstance(parsed, dict):
        raise ValueError("Matchmaker response must be a JSON object")
    return parsed


def _cloudflare_generate(prompt):
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    if not token or not account_id:
        raise RuntimeError("Workers AI credentials missing")
    model = os.environ.get("MATCHMAKER_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    url = (
        "https://api.cloudflare.com/client/v4/accounts/"
        + quote(account_id, safe="")
        + "/ai/run/"
        + model
    )
    response = requests.post(
        url,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": 1800,
            "temperature": 0.1,
            "reasoning_effort": "none",
            "chat_template_kwargs": {"enable_thinking": False},
        },
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    if response.status_code == 429:
        detail = ""
        try:
            errors = (response.json() or {}).get("errors") or []
            detail = "; ".join(
                str(e.get("code", "")) + " " + str(e.get("message", ""))
                for e in errors if isinstance(e, dict)
            )
        except Exception:
            detail = ""
        if "4006" in detail or "neuron" in detail.casefold() or "free allocation" in detail.casefold():
            raise MatchmakerQuotaExhausted(f"Workers AI quota exhausted (429): {detail[:300]}")
    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        snippet = ""
        try:
            snippet = response.text[:300]
        except Exception:
            snippet = ""
        raise RuntimeError(f"Workers AI HTTP {response.status_code}: {snippet}") from exc
    payload = response.json()
    if isinstance(payload, dict) and payload.get("success") is False:
        raise RuntimeError("Workers AI returned success=false")
    result = payload.get("result") if isinstance(payload, dict) else None
    choices = result.get("choices") if isinstance(result, dict) else None
    if not isinstance(choices, list) or not choices:
        choices = payload.get("choices") if isinstance(payload, dict) else None
    if not isinstance(choices, list) or not choices:
        raise ValueError("Workers AI response has no choices")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, list):
        content = " ".join(
            part.get("text", "") for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        )
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Workers AI returned no publishable content")
    usage = payload.get("usage") or (result.get("usage") if isinstance(result, dict) else {}) or {}
    _logger.info(
        "MATCHMAKER_MODEL_USAGE model=%s prompt_tokens=%s completion_tokens=%s total_tokens=%s neurons=%s",
        model, usage.get("prompt_tokens", "none"), usage.get("completion_tokens", "none"),
        usage.get("total_tokens", "none"), usage.get("neurons", "none"),
    )
    return content


def _story_evidence(row):
    headline = str(row["headline"] or "").strip()
    summary = str(row["summary_60"] or "").strip()
    return "\n".join(part for part in (headline, summary) if part)


def _teaser_text(text, limit=CANDIDATE_TEASER_CHARS):
    """First sentence of a summary, word-boundary trimmed (Matchmaker diet)."""
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return ""
    sentence_end = -1
    for idx, ch in enumerate(cleaned):
        if ch in ".!?" and not (idx + 1 < len(cleaned) and cleaned[idx + 1].isdigit()):
            sentence_end = idx
            break
    sentence = (cleaned[: sentence_end + 1] if sentence_end >= 0 else cleaned).strip()
    if len(sentence) <= limit:
        return sentence
    head = sentence[:limit]
    last_space = head.rfind(" ")
    return (head[:last_space] if last_space > 40 else head).rstrip() + "…"


def _trim_note_items(values, max_items=3, max_chars=90):
    trimmed = []
    for value in list(values or [])[:max_items]:
        text = " ".join(str(value or "").split())
        if text:
            trimmed.append(text[:max_chars])
    return trimmed


def _row_get(row, key, default=None):
    try:
        return row[key]
    except (IndexError, KeyError, TypeError):
        return default


def _has_ai_columns(conn) -> bool:
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(stories)").fetchall()}
    except Exception:
        return False
    return {"subcategory_slugs", "business_impact"}.issubset(cols)


def _story_business_eligible(headline, row) -> bool:
    """Keyword relevance gate, plus Batch 3 AI business-impact placements."""
    if is_business_relevant(headline, {"category_slug": _row_get(row, "rss_category_slug") or ""}):
        return True
    return bool(_row_get(row, "business_impact"))


def _row_subcategories(row) -> set:
    raw = _row_get(row, "subcategory_slugs")
    if not raw:
        return set()
    try:
        values = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return set()
    return {str(v) for v in values} if isinstance(values, list) else set()


def _recency_bonus(note_date, story_date):
    try:
        note_day = datetime.strptime(str(note_date or "")[:10], "%Y-%m-%d").date()
        story_day = datetime.strptime(str(story_date or "")[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return 0
    days = abs((story_day - note_day).days)
    if days <= 7:
        return 2
    if days <= 30:
        return 1
    return 0


def _prefilter_candidates(story_row, entries):
    """Rank fetched candidates against the new story; keep the strongest
    PROMPT_CANDIDATE_LIMIT for the model payload. Deterministic lexical
    scoring (no extra AI calls): headline token overlap counts double,
    same-category and recency add small bonuses."""
    if len(entries) <= PROMPT_CANDIDATE_LIMIT:
        return entries
    target_headline = _event_tokens(story_row["headline"] or "")
    target_summary = _event_tokens(story_row["summary_60"] or "")
    target_slug = story_row["rss_category_slug"] or ""
    target_subs = _row_subcategories(story_row)
    target_date = str(story_row["published_at"] or "")[:10]
    scored = []
    for entry in entries:
        row = entry["row"]
        score = 0
        score += 2 * len(target_headline & _event_tokens(row["headline"] or ""))
        score += len(target_summary & _event_tokens(row["summary_60"] or ""))
        if target_slug and (row["rss_category_slug"] or "") == target_slug:
            score += 3
        score += 4 * len(target_subs & _row_subcategories(row))
        score += _recency_bonus(row["note_date"], target_date)
        scored.append((score, entry))
    scored.sort(
        key=lambda item: (item[0], str(item[1]["row"]["note_date"] or ""), item[1]["story_id"]),
        reverse=True,
    )
    return [entry for _score, entry in scored[:PROMPT_CANDIDATE_LIMIT]]


def _index_note_payload(note):
    return {
        "force_changed": " ".join(str(note["force_changed"] or "").split())[:140],
        "directly_affected": _trim_note_items(json.loads(note["directly_affected"] or "[]")),
        "unstated_affected": _trim_note_items(json.loads(note["unstated_affected"] or "[]")),
        "founder_decision_touched": " ".join(str(note["founder_decision_touched"] or "").split())[:120],
        "hedge_level": str(note["hedge_level"] or ""),
        "note_date": str(note["note_date"] or ""),
    }


_EVENT_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "have", "has", "were",
    "was", "are", "will", "would", "could", "into", "over", "under", "after",
    "before", "between", "across", "against", "among", "through", "during",
    "about", "amid", "says", "said", "say", "also", "more", "than", "then",
    "them", "they", "been", "being", "their", "there", "these", "those",
    "when", "while", "what", "which", "upon",
})


def _event_tokens(text):
    return {
        token for token in re.findall(r"[a-z0-9]+", str(text or "").casefold())
        if len(token) >= 4 and token not in _EVENT_STOPWORDS
    }


def _jaccard(left, right):
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _same_event(headline_a, evidence_a, headline_b, evidence_b):
    """True when two candidates report the same underlying event.

    Headline token overlap catches near-identical headlines; evidence
    (headline+summary) overlap with at least two distinctive shared tokens
    catches paraphrased same-event coverage without clustering merely
    same-company/different-event stories.
    """
    if _jaccard(_event_tokens(headline_a), _event_tokens(headline_b)) >= 0.5:
        return True
    tokens_a, tokens_b = _event_tokens(evidence_a), _event_tokens(evidence_b)
    if not tokens_a or not tokens_b:
        return False
    distinctive = {t for t in (tokens_a & tokens_b) if len(t) >= 5 or t.isdigit()}
    similarity = _jaccard(tokens_a, tokens_b)
    return (
        (similarity >= 0.35 and len(distinctive) >= 2)
        or (similarity >= 0.25 and len(distinctive) >= 3)
    )


def _validate_payload(payload, current_id, current_evidence, candidate_map, note_date):
    note = payload.get("index_note")
    connections = payload.get("connections")
    if not isinstance(note, dict) or not isinstance(connections, list):
        raise ValueError("Matchmaker response missing index_note or connections")

    force = str(note.get("force_changed") or "").strip()
    direct = note.get("directly_affected")
    unstated = note.get("unstated_affected")
    decision = str(note.get("founder_decision_touched") or "").strip()
    hedge = str(note.get("hedge_level") or "").strip().lower()
    if not force or not isinstance(direct, list) or not isinstance(unstated, list):
        raise ValueError("Matchmaker index note is incomplete")
    if not decision or hedge not in {"stated", "implied", "possible"}:
        raise ValueError("Matchmaker index note decision/hedge is invalid")
    if any(not isinstance(item, str) or not item.strip() for item in direct + unstated):
        raise ValueError("Matchmaker affected-layer entries must be non-empty strings")

    accepted = []
    seen = set()
    accepted_events = []
    accepted_hooks = []
    for item in connections:
        if not isinstance(item, dict):
            continue
        try:
            target_id = int(item.get("to_story_id"))
        except (TypeError, ValueError):
            continue
        if target_id == current_id or target_id in seen or target_id not in candidate_map:
            continue
        evidence_from = str(item.get("evidence_from_story") or "").strip()
        evidence_to = str(item.get("evidence_to_story") or "").strip()
        hook = str(item.get("why_it_matters_hook") or "").strip()
        shared_force = str(item.get("shared_force") or "").strip()
        decision_touched = str(item.get("founder_decision_touched") or "").strip()
        relationship = str(item.get("relationship_type") or "").strip().lower()
        hedge_level = str(item.get("hedge_level") or "").strip().lower()
        if relationship not in {"stated", "implied", "possible"}:
            continue
        if hedge_level not in {"stated", "implied", "possible"}:
            continue
        if (
            not hook or not shared_force or not decision_touched
            or decision_touched.casefold() in {"no clear decision identified", "none", "n/a"}
            or hedge_level != relationship
        ):
            continue
        if re.search(r"\bwill\b|\bguarantee(?:s|d)?\b|\bcertainly\b", hook, re.I):
            continue
        if relationship != "stated" and not re.search(r"\b(may|might|could|possibly|potentially)\b", hook, re.I):
            continue
        if not _quote_supported(evidence_from, current_evidence):
            continue
        if not _quote_supported(evidence_to, candidate_map[target_id]["evidence"]):
            continue
        candidate = candidate_map[target_id]
        hook_tokens = _event_tokens(hook)
        if any(_jaccard(hook_tokens, accepted_hook) >= 0.75 for accepted_hook in accepted_hooks):
            continue
        if any(
            _same_event(candidate.get("headline", ""), candidate.get("evidence", ""), other_headline, other_evidence)
            for other_headline, other_evidence in accepted_events
        ):
            continue
        accepted.append({
            "to_story_id": target_id,
            "why_it_matters_hook": hook,
            "shared_force": shared_force,
            "relationship_type": relationship,
            "evidence_from_story": evidence_from,
            "evidence_to_story": evidence_to,
            "founder_decision_touched": decision_touched,
            "hedge_level": hedge_level,
        })
        seen.add(target_id)
        accepted_events.append((candidate.get("headline", ""), candidate.get("evidence", "")))
        accepted_hooks.append(hook_tokens)

    return {
        "force_changed": force,
        "directly_affected": direct,
        "unstated_affected": unstated,
        "founder_decision_touched": decision,
        "hedge_level": hedge,
        "note_date": note_date,
    }, accepted


def match_story(conn, story_id, publish_after_matchmaker=False, model_call=None):
    """Index one finished story and save only evidence-validated connections."""
    _has_ai = _has_ai_columns(conn)
    _ai_story_cols = ", subcategory_slugs, business_impact" if _has_ai else ""
    story = conn.execute(
        "SELECT id, headline, summary_60, published_at, rss_category_slug, moderation_status"
        + _ai_story_cols
        + " FROM stories WHERE id = ?",
        (int(story_id),),
    ).fetchone()
    if not story:
        return {"status": "missing_story", "connections": 0}
    if not _story_business_eligible(story["headline"], story):
        return {"status": "irrelevant_story", "connections": 0}
    evidence = _story_evidence(story)
    existing = conn.execute(
        "SELECT status, publish_after_matchmaker FROM story_index_notes WHERE story_id = ?",
        (int(story_id),),
    ).fetchone()
    if existing and str(existing["status"]) == "complete":
        return {"status": "already_complete", "connections": 0}
    if existing:
        publish_after_matchmaker = bool(existing["publish_after_matchmaker"])
    else:
        conn.execute(
            "INSERT INTO story_index_notes (story_id, status, publish_after_matchmaker) "
            "VALUES (?, 'pending', ?)",
            (int(story_id), 1 if publish_after_matchmaker else 0),
        )
        conn.commit()
    if not str(story["summary_60"] or "").strip():
        return {"status": "summary_missing", "connections": 0}
    if (
        publish_after_matchmaker
        and str(story["moderation_status"] or "") == "pending"
        and summary_gate_reason(story["summary_60"])
    ):
        # Fail closed: never publish a story whose stored summary violates
        # the 45-68 word QA gate, whatever writer produced it. The pending
        # retry pipeline clears the summary so it is regenerated.
        return {"status": "summary_gate_failed", "connections": 0}

    _ai_s_cols = ", s.subcategory_slugs, s.business_impact" if _has_ai else ""
    candidates = conn.execute(
        """SELECT s.id, s.headline, s.summary_60, s.rss_category_slug""" + _ai_s_cols + """, n.force_changed,
                  n.directly_affected, n.unstated_affected,
                  n.founder_decision_touched, n.hedge_level, n.note_date
           FROM story_index_notes n
           JOIN stories s ON s.id = n.story_id
           WHERE n.status = 'complete' AND n.story_id <> ?
           ORDER BY n.note_date DESC, n.story_id DESC LIMIT ?""",
        (int(story_id), MAX_CANDIDATES),
    ).fetchall()
    prefilter_entries = []
    for row in candidates:
        if not _story_business_eligible(row["headline"], row):
            continue
        prefilter_entries.append({"row": row, "story_id": int(row["id"])})
    candidate_map = {}
    candidate_payload = []
    for entry in _prefilter_candidates(story, prefilter_entries):
        row = entry["row"]
        candidate_id = entry["story_id"]
        candidate_evidence = _story_evidence(row)
        candidate_map[candidate_id] = {"evidence": candidate_evidence, "headline": str(row["headline"] or "")}
        candidate_payload.append({
            "story_id": candidate_id,
            "headline": str(row["headline"] or ""),
            "summary": _teaser_text(row["summary_60"], CANDIDATE_TEASER_CHARS),
            "index_note": _index_note_payload(row),
        })

    note_date = str(story["published_at"] or datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    request_payload = {
        "new_story": {
            "story_id": int(story_id),
            "headline": str(story["headline"] or ""),
            "summary": str(story["summary_60"] or ""),
            "evidence_text": evidence,
            "date": note_date,
        },
        "site_index": candidate_payload,
    }
    call = model_call or _cloudflare_generate
    raw = call(json.dumps(request_payload, ensure_ascii=False, separators=(",", ":")))
    payload = _parse_json_response(raw)
    index_note, accepted = _validate_payload(
        payload, int(story_id), evidence, candidate_map, note_date
    )

    conn.execute(
        """UPDATE story_index_notes
           SET status = 'complete', force_changed = ?, directly_affected = ?,
               unstated_affected = ?, founder_decision_touched = ?,
               hedge_level = ?, note_date = ?, updated_at = CURRENT_TIMESTAMP
           WHERE story_id = ?""",
        (
            index_note["force_changed"],
            json.dumps(index_note["directly_affected"], ensure_ascii=False),
            json.dumps(index_note["unstated_affected"], ensure_ascii=False),
            index_note["founder_decision_touched"],
            index_note["hedge_level"],
            index_note["note_date"],
            int(story_id),
        ),
    )
    for item in accepted:
        conn.execute(
            """INSERT OR IGNORE INTO story_connections
               (from_story_id, to_story_id, why_it_matters_hook, shared_force,
                relationship_type, evidence_from_story, evidence_to_story,
                founder_decision_touched, hedge_level)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                int(story_id), item["to_story_id"], item["why_it_matters_hook"],
                item["shared_force"], item["relationship_type"],
                item["evidence_from_story"], item["evidence_to_story"],
                item["founder_decision_touched"], item["hedge_level"],
            ),
        )
    if publish_after_matchmaker:
        conn.execute(
            "UPDATE stories SET moderation_status = 'approved' "
            "WHERE id = ? AND moderation_status = 'pending'",
            (int(story_id),),
        )
        conn.execute(
            "UPDATE story_index_notes SET publish_after_matchmaker = 0 WHERE story_id = ?",
            (int(story_id),),
        )
    conn.commit()
    return {"status": "complete", "connections": len(accepted)}


def backfill_matchmaker(limit=50, model_call=None):
    """Index the next bounded batch of unindexed stories (oldest first) and report coverage/evidence for audit."""
    safe_limit = max(0, min(50, int(limit)))
    if safe_limit == 0:
        return {
            "selected": 0, "completed": 0, "failed": 0, "connections": 0, "quota_exhausted": False,
            "story_ids": [], "story_results": [],
            "coverage": {"one_plus": 0, "one_plus_pct": 0.0, "three_plus": 0, "three_plus_pct": 0.0},
            "connection_sample": [],
        }
    from database import db_connection

    with db_connection() as conn:
        ensure_matchmaker_schema(conn)
        # Walk the archive oldest-first: only stories without a complete
        # index note are eligible, never-attempted stories before pending
        # retries. Repeated runs therefore advance through older stories
        # instead of revisiting the newest 50 (which are already complete).
        _backfill_ai_cols = ", s.subcategory_slugs, s.business_impact" if _has_ai_columns(conn) else ""
        rows = conn.execute(
            """SELECT s.id, s.headline, s.rss_category_slug""" + _backfill_ai_cols + """
               FROM stories s
               LEFT JOIN story_index_notes n ON n.story_id = s.id
               WHERE s.moderation_status = 'approved'
                 AND TRIM(COALESCE(s.summary_60, '')) <> ''
                 AND (n.story_id IS NULL OR n.status <> 'complete')
               ORDER BY
                 CASE WHEN n.story_id IS NULL THEN 0 ELSE 1 END,
                 COALESCE(NULLIF(s.published_at, ''), s.created_at) ASC,
                 s.id ASC
               LIMIT ?""",
            (min(2000, max(500, safe_limit * 20)),),
        ).fetchall()
        eligible_rows = [
        row for row in rows
        if _story_business_eligible(row["headline"], row)
    ][:safe_limit]
    story_ids = [int(row["id"]) for row in eligible_rows]
    headlines = {int(row["id"]): str(row["headline"] or "") for row in eligible_rows}

    completed = failed = connections = 0
    quota_exhausted = False
    story_results = []
    for current_id in story_ids:
        result = None
        error = None
        for attempt in range(2):
            try:
                with db_connection() as conn:
                    result = match_story(conn, current_id, model_call=model_call)
                    count_row = conn.execute(
                        "SELECT COUNT(*) FROM story_connections WHERE from_story_id = ? OR to_story_id = ?",
                        (current_id, current_id),
                    ).fetchone()
                    connection_count = int(count_row[0] or 0)
                error = None
                break
            except MatchmakerQuotaExhausted as exc:
                quota_exhausted = True
                _logger.warning(
                    "MATCHMAKER_QUOTA_EXHAUSTED story_id=%s error=%s",
                    current_id, str(exc)[:300],
                )
                break
            except requests.exceptions.Timeout as exc:
                error = exc
                if attempt == 0:
                    _logger.warning(
                        "MATCHMAKER_RETRY story_id=%s error_type=%s attempt=1",
                        current_id, type(exc).__name__,
                    )
                    continue
                break
            except Exception as exc:
                error = exc
                break

        if quota_exhausted:
            story_results.append({
                "story_id": current_id,
                "headline": headlines.get(current_id, ""),
                "status": "quota_exhausted",
                "connection_count": 0,
            })
            break

        if error is not None:
            failed += 1
            story_results.append({
                "story_id": current_id,
                "headline": headlines.get(current_id, ""),
                "status": "failed",
                "connection_count": 0,
                "error_type": type(error).__name__,
            })
            _logger.warning(
                "MATCHMAKER_FAILED story_id=%s error_type=%s error=%s",
                current_id, type(error).__name__, str(error)[:300],
            )
            continue

        if result["status"] in {"complete", "already_complete"}:
            completed += 1
            connections += int(result.get("connections", 0))
        else:
            failed += 1
        story_results.append({
            "story_id": current_id,
            "headline": headlines.get(current_id, ""),
            "status": result["status"],
            "connection_count": connection_count,
        })

    sample_ids = [item["story_id"] for item in story_results]
    connection_sample = []
    if sample_ids:
        placeholders = ",".join("?" for _ in sample_ids)
        with db_connection() as conn:
            rows = conn.execute(
                f"""SELECT c.id AS connection_id,
                           c.from_story_id, c.to_story_id,
                           sf.headline AS from_headline,
                           sf.summary_60 AS from_summary,
                           st.headline AS to_headline,
                           st.summary_60 AS to_summary,
                           c.why_it_matters_hook, c.shared_force,
                           c.relationship_type, c.evidence_from_story,
                           c.evidence_to_story, c.founder_decision_touched,
                           c.hedge_level
                    FROM story_connections c
                    JOIN stories sf ON sf.id = c.from_story_id
                    JOIN stories st ON st.id = c.to_story_id
                    WHERE c.from_story_id IN ({placeholders})
                       OR c.to_story_id IN ({placeholders})
                    ORDER BY c.created_at DESC, c.id DESC
                    LIMIT 50""",
                tuple(sample_ids + sample_ids),
            ).fetchall()
            connection_sample = [dict(row) for row in rows]

    one_plus = sum(1 for item in story_results if item["connection_count"] >= 1)
    three_plus = sum(1 for item in story_results if item["connection_count"] >= 3)
    denominator = len(story_results)
    return {
        "selected": denominator,
        "completed": completed,
        "failed": failed,
        "connections": connections,
        "quota_exhausted": quota_exhausted,
        "story_ids": sample_ids,
        "story_results": story_results,
        "coverage": {
            "one_plus": one_plus,
            "one_plus_pct": round(one_plus * 100 / denominator, 1) if denominator else 0.0,
            "three_plus": three_plus,
            "three_plus_pct": round(three_plus * 100 / denominator, 1) if denominator else 0.0,
        },
        "connection_sample": connection_sample,
    }
