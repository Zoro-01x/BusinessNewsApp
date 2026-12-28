"""Metadata-only directional relevance links for story detail pages."""
import html
import json
import re
from editorial_quality import classify_business_feed

STOPWORDS = {"about","after","again","also","amid","among","and","are","around","because","been","before","being","between","both","but","could","does","down","during","each","from","have","into","just","more","most","much","must","near","over","same","says","said","some","such","than","that","their","them","then","there","these","they","this","those","through","under","until","very","was","were","what","when","where","which","while","will","with","would","your","company","companies","business","businesses","report","according","year","years","today","latest","news","new","old","one","two","three","first","second","third","quarter","quarterly","percent","per","cent"}
STOPWORDS.update({"the","for","you","its","has","had","can","may","not","all","out","off","get","got","use","used","via","how","why","who","also","than","into","onto","per","any","our","his","her","their","there","then","here","been","being","does","did","will","would","could","should","might","must","a","an","is","it","on","in","at","to","of","by","as","from","or","if","so","up","down","over","under","after","before","during","about","around","between","through","while","within","without","than","both","each","few","many","most","some","such","same","other","another","more","less","much","very","own","only","just","now","new","old","first","last","next","back","again","still","even","also","said","says","say","according","reported","reports","reporting","news","story","stories","article","articles","bank","banks","lender","lenders","financial","finance","market","markets","stock","stocks","share","shares","investor","investors","economy","economic","growth","sector","industry","rate","rates"})

def _normalized_numbers(value):
    found = set()
    pattern = r"(?<![A-Za-z0-9])(?:[$₹€£]\s*)?(\d[\d,]*(?:\.\d+)?)"
    for match in re.finditer(pattern, str(value or "")):
        found.add(match.group(1).replace(",", ""))
    return found


def _text(story, key):
    """Read a field from dicts and sqlite rows without requiring article content."""
    try:
        value = story[key]
    except (KeyError, IndexError, TypeError):
        return ""
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        return " ".join(str(item) for item in value if item is not None)
    return str(value)


def _list_values(story, key):
    value = story.get(key) if isinstance(story, dict) else _text(story, key)
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
            if isinstance(decoded, list):
                return [str(item).strip() for item in decoded if str(item).strip()]
        except (ValueError, TypeError):
            pass
        return [part.strip() for part in re.split(r"[,;|]", value) if part.strip()]
    return []


def _date_key(story):
    return _text(story, "published_at") or _text(story, "created_at")


_ENTITY_STOP = {
    "india", "indian", "world", "business", "economy", "market", "markets",
    "bank", "banks", "lender", "lenders", "company", "companies", "sector",
    "industry", "government", "centre", "state", "states", "people", "users",
    "consumers", "investors", "customers", "borrowers", "housing", "home", "loans", "loan", "prices", "price",
    "rate", "rates", "credit", "deposits", "jobs", "hiring", "tax", "taxes",
    "us", "uk", "ai", "the", "this", "that", "after", "before",
}
_ENTITY_STOP.update(STOPWORDS)


def _tokens(value):
    """Normalize searchable metadata tokens; never reads article content."""
    clean = html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    clean = re.sub(r"https?://\S+", " ", clean)
    raw = re.findall(r"[a-z][a-z0-9]{2,}", clean.casefold())
    normalized = {
        token[:-1] if token.endswith("s") and len(token) > 4 and not token.endswith("ss") else token
        for token in raw
    }
    return {token for token in normalized if token not in STOPWORDS}


def _metadata_text(story):
    """Only fields that are available on the public story list are used."""
    return " ".join(
        [_text(story, "headline"), _text(story, "summary_60")]
        + _list_values(story, "tags")
        + _list_values(story, "impact_tags")
    )


_KNOWN_ENTITY_ANCHORS = (
    "natural gas", "gold", "silver", "oil", "crude", "copper", "wheat",
    "rbi", "sebi", "nse", "bse", "cdsl", "nsdl", "epfo", "gst",
)


_COMMON_CAPITALIZED = {
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "foreign", "global", "local", "national", "international", "here", "there",
    "what", "when", "where", "why", "how", "govt", "government", "market",
    "markets", "bank", "banks", "stock", "stocks", "shares", "company", "companies",
    "lenders", "borrowers", "business", "economy", "industry", "sector", "tv",
}
_ORG_SUFFIXES = {"bank", "banks", "group", "holdings", "industries", "motors", "limited", "ltd", "inc", "corp", "corporation", "board"}


def _named_entities(story):
    """Extract conservative anchors; sentence-case generic words are not entities."""
    supplied = story.get("entities") if isinstance(story, dict) else None
    if isinstance(supplied, (list, tuple, set)) and supplied:
        return {re.sub(r"[^a-z0-9]+", " ", str(item).casefold()).strip() for item in supplied if str(item).strip()}
    text = " ".join((_text(story, "headline"), _text(story, "summary_60")))
    found = set()
    # Acronyms and known named anchors are safe single-token anchors.
    for acronym in re.findall(r"(?<![A-Za-z0-9])[A-Z][A-Z0-9&.-]{1,7}(?![A-Za-z0-9])", text):
        normalized = re.sub(r"[^a-z0-9]+", " ", acronym.casefold()).strip()
        if normalized and normalized not in _ENTITY_STOP and normalized not in _COMMON_CAPITALIZED:
            found.add(normalized)
    for match in re.findall(
        r"\b(?:[A-Z][A-Za-z0-9&.'’()-]*)(?:\s+[A-Z][A-Za-z0-9&.'’()-]*){1,3}\b",
        text,
    ):
        normalized = re.sub(r"[^a-z0-9]+", " ", match.casefold()).strip()
        words = normalized.split()
        if len(words) < 2 or words[0] in _COMMON_CAPITALIZED:
            continue
        meaningful = [word for word in words if len(word) >= 3 and word not in _ENTITY_STOP and word not in _COMMON_CAPITALIZED]
        # Retain recognizable company/institution names such as "Yes Bank" and
        # multi-token people/company names, but reject generic adjective+noun pairs.
        has_org_suffix = bool(words[-1] in _ORG_SUFFIXES)
        if len(meaningful) >= 2 or (has_org_suffix and len(meaningful) >= 1):
            found.add(normalized)
    folded = text.casefold()
    for anchor in _KNOWN_ENTITY_ANCHORS:
        if re.search(r"(?<![a-z0-9])" + re.escape(anchor) + r"(?![a-z0-9])", folded):
            found.add(anchor)
    for anchor in ("bank of india", "state bank of india", "reserve bank of india"):
        if re.search(r"(?<![a-z0-9])" + re.escape(anchor) + r"(?![a-z0-9])", folded):
            found.add(anchor)
    return found


def _entity_kind(entity, current, candidate):
    """Describe a shared named anchor without treating generic finance words as entities."""
    joined = " ".join((_metadata_text(current), _metadata_text(candidate))).casefold()
    if any(word in entity.split() for word in ("rbi", "government", "ministry", "regulator", "policy", "scheme", "act")):
        return "policy or regulator"
    if any(word in entity.split() for word in ("gold", "silver", "oil", "crude", "copper", "wheat", "gas")):
        return "commodity"
    if re.search(r"\b(?:ltd|limited|inc|corp|corporation|bank|group|motors|industries)\b", entity):
        return "company"
    return "named entity"


_UPSTREAM_SIGNALS = {
    "announce", "announced", "announces", "approve", "approved", "approval", "ban", "banned", "change", "changed",
    "cut", "cuts", "decline", "declined", "fell", "fall", "hike", "hiked", "increase", "increased", "introduce", "introduced",
    "launch", "launched", "raise", "raised", "reduce", "reduced", "reduction", "rule",
    "rules", "shortage", "surge", "tariff", "tariffs", "tax", "taxes", "policy",
    "prices", "price", "demand", "supply", "production", "outage", "strike",
}
_DOWNSTREAM_SIGNALS = {
    "affect", "affected", "impact", "pressure", "risk", "response", "respond", "seek", "sought", "request", "requested",
    "relief", "cost", "payment", "lend", "lending", "borrow", "borrowing", "sale", "profit",
    "margin", "hire", "hiring", "job", "investment", "invest", "exposure", "loss", "gain", "warn", "warning",
}


def _distinctive_topic_tokens(story, shared_entity):
    """Use headline event terms only; summaries often repeat background boilerplate."""
    generic = {
        "rule", "rules", "push", "attract", "fund", "funds", "foreign", "global",
        "corporate", "cost", "costs", "borrow", "borrowing", "bank", "banks",
        "banking", "failed", "transaction", "transactions", "pay", "daily",
        "compensation", "explain", "explained", "report", "reports", "amid",
        "stakeholder", "policy", "policies", "regulation", "regulations",
        "finance", "financial", "investment", "investments", "invest", "market",
        "markets", "lender", "lenders", "economy", "economic", "landscape",
        "draft", "approval", "approve", "approved", "reshape", "reshaped",
    }
    anchor_parts = set(shared_entity.split())
    return _tokens(_text(story, "headline")) - generic - anchor_parts


def _topic_coherence(current, candidate, shared_entity):
    """Require a shared event term; WPI index revisions are a narrow taxonomy-backed exception."""
    shared_terms = _distinctive_topic_tokens(current, shared_entity) & _distinctive_topic_tokens(candidate, shared_entity)
    current_subcategory = _text(current, "rss_subcategory_slug")
    candidate_subcategory = _text(candidate, "rss_subcategory_slug")
    same_subcategory = bool(current_subcategory and current_subcategory == candidate_subcategory)
    # WPI is a specific published index. In this narrow case its same-subcategory
    # chronology is sufficient even when the two headlines describe different stages.
    if shared_terms:
        return True, sorted(shared_terms)
    if shared_entity == "wpi" and same_subcategory and current_subcategory == "economy-gdp":
        return True, ["wpi-index-same-subcategory"]
    return False, []


def _relationship_evidence(current, candidate, shared_entity):
    """Require an earlier condition/change and a later response/effect around one named anchor."""
    current_time, candidate_time = _date_key(current), _date_key(candidate)
    if candidate_time < current_time:
        earlier, later = candidate, current
        current_direction = "upstream"
    else:
        earlier, later = current, candidate
        current_direction = "downstream"
    earlier_tokens = _tokens(_metadata_text(earlier))
    later_tokens = _tokens(_metadata_text(later))
    upstream_terms = sorted(earlier_tokens & _UPSTREAM_SIGNALS)
    downstream_terms = sorted(later_tokens & _DOWNSTREAM_SIGNALS)
    if not upstream_terms or not downstream_terms:
        return None, None
    entity_kind = _entity_kind(shared_entity, current, candidate)
    relation = (
        f"Shared {entity_kind} “{shared_entity}”: the earlier story reports "
        f"{', '.join(upstream_terms[:3])}; the later story reports "
        f"{', '.join(downstream_terms[:3])}."
    )
    return relation, current_direction


def score_relevant_link(current, candidate):
    """Score a metadata-only link with a named anchor, chronology and explicit rationale."""
    for story in (current, candidate):
        quality = classify_business_feed(
            _text(story, "headline"), _text(story, "summary_60"),
            _text(story, "source_url"), _text(story, "rss_category_slug"),
            _text(story, "rss_subcategory_slug"),
        )
        if not quality["eligible"]:
            return None
    current_time, candidate_time = _date_key(current), _date_key(candidate)
    if not current_time or not candidate_time or current_time == candidate_time:
        return None

    current_entities = _named_entities(current)
    candidate_entities = _named_entities(candidate)
    # A shared anchor must appear in both headlines. Summary-only overlap is
    # too weak: it can connect unrelated stories through background mentions.
    current_headline = {"headline": _text(current, "headline"), "summary_60": ""}
    candidate_headline = {"headline": _text(candidate, "headline"), "summary_60": ""}
    current_headline_entities = _named_entities(current_headline)
    candidate_headline_entities = _named_entities(candidate_headline)
    shared_entities = sorted(
        (current_entities & candidate_entities) & (current_headline_entities & candidate_headline_entities),
        key=lambda value: (-len(value.split()), -len(value), value),
    )
    if not shared_entities:
        return None

    # A named anchor alone is insufficient: require a shared distinctive event term.
    # WPI has a narrow same-subcategory exception for index-series revision coverage.
    selected = None
    direction = None
    rationale = None
    topic_terms = []
    for entity in shared_entities:
        coherent, terms = _topic_coherence(current, candidate, entity)
        if not coherent:
            continue
        rationale, direction = _relationship_evidence(current, candidate, entity)
        if rationale:
            selected = entity
            topic_terms = terms
            break
    if not selected:
        return None

    earlier = candidate if candidate_time < current_time else current
    later = current if candidate_time < current_time else candidate
    earlier_date = _date_key(earlier)
    later_date = _date_key(later)
    if direction == "upstream":
        direction_label = "upstream"
        explanation = (
            f"The candidate is upstream: it predates this story ({earlier_date}); "
            f"the earlier report describes a condition/change and this later report "
            f"describes a response or related business development ({later_date}). "
            "This is a directional editorial link, not proof of causation."
        )
    else:
        direction_label = "downstream"
        explanation = (
            f"The candidate is downstream: it follows this story ({later_date}); "
            f"this earlier report describes a condition/change ({earlier_date}) and "
            "the later candidate describes a response or related business development. "
            "This is a directional editorial link, not proof of causation."
        )
    shared_numbers = sorted(
        _normalized_numbers(_text(current, "headline") + " " + _text(current, "summary_60"))
        & _normalized_numbers(_text(candidate, "headline") + " " + _text(candidate, "summary_60"))
    )
    numeric_note = (
        " Shared numeric references in headline/summary: " + ", ".join(shared_numbers[:4]) + "."
        if shared_numbers else ""
    )
    current_category = _text(current, "rss_category_slug")
    candidate_category = _text(candidate, "rss_category_slug")
    current_subcategory = _text(current, "rss_subcategory_slug")
    candidate_subcategory = _text(candidate, "rss_subcategory_slug")
    same_category = bool(current_category and current_category == candidate_category)
    same_subcategory = bool(current_subcategory and current_subcategory == candidate_subcategory)
    taxonomy_note = (
        f" Both stories are classified as {current_category}/{current_subcategory}; taxonomy corroborates the link but does not establish it."
        if same_category and same_subcategory else ""
    )
    return {
        "direction": direction_label,
        "link_type": "topic",
        "score": 0.88 if shared_numbers else 0.85,
        "evidence": rationale + numeric_note + taxonomy_note,
        "evidence_terms": [selected] + topic_terms[:4] + shared_numbers[:4],
        "shared_entity": selected,
        "shared_numbers": shared_numbers,
        "same_category": same_category,
        "same_subcategory": same_subcategory,
        "chronology": f"{earlier_date} → {later_date}",
        "curiosity_reason": rationale + numeric_note + taxonomy_note + " " + explanation,
    }


def relevant_link_rejection_reason(current, candidate):
    """Explain why a metadata-only pair did not qualify as an evidence chain."""
    current_date, candidate_date = _date_key(current), _date_key(candidate)
    if not current_date or not candidate_date:
        return "missing_publication_time"
    if current_date == candidate_date:
        return "same_publication_time"
    current_quality = classify_business_feed(
        _text(current, "headline"), _text(current, "summary_60"),
        _text(current, "source_url"), _text(current, "rss_category_slug"),
        _text(current, "rss_subcategory_slug"),
    )
    candidate_quality = classify_business_feed(
        _text(candidate, "headline"), _text(candidate, "summary_60"),
        _text(candidate, "source_url"), _text(candidate, "rss_category_slug"),
        _text(candidate, "rss_subcategory_slug"),
    )
    if not current_quality["eligible"] or not candidate_quality["eligible"]:
        return "ineligible_content"
    if not (_named_entities(current) & _named_entities(candidate)):
        return "no_shared_named_entity_company_policy_or_commodity"
    return "no_chronological_upstream_downstream_relationship_evidence"


def build_relevant_news(current, candidates, limit=3, include_meta=False):
    """Build metadata evidence chains; expose private QA diagnostics when requested."""
    result = {"upstream": [], "downstream": []}
    rejected = {}
    accepted = []
    seen_candidate_ids = set()
    current_id = _text(current, "id")
    for candidate in candidates:
        candidate_id = _text(candidate, "id")
        if not candidate_id or candidate_id == current_id or candidate_id in seen_candidate_ids:
            continue
        seen_candidate_ids.add(candidate_id)
        candidate_quality = classify_business_feed(
            _text(candidate, "headline"), _text(candidate, "summary_60"),
            _text(candidate, "source_url"), _text(candidate, "rss_category_slug"),
            _text(candidate, "rss_subcategory_slug"),
        )
        if not candidate_quality["eligible"]:
            reason = "ineligible_content"
            rejected[reason] = rejected.get(reason, 0) + 1
            continue
        link = score_relevant_link(current, candidate)
        if not link:
            reason = relevant_link_rejection_reason(current, candidate)
            rejected[reason] = rejected.get(reason, 0) + 1
            continue
        accepted.append((candidate, link))
        result[link["direction"]].append({
            "id": candidate.get("id"), "headline": _text(candidate, "headline"),
            "hook_headline": _text(candidate, "hook_headline") or _text(candidate, "headline"),
            "curiosity_reason": link["curiosity_reason"],
            "published_at": _text(candidate, "published_at") or _text(candidate, "created_at"),
            "category_name": _text(candidate, "category_name"),
            "category_slug": _text(candidate, "rss_category_slug"),
            "link_score": link["score"], "link_evidence": link["evidence"],
            "link_type": link["link_type"], "evidence_terms": link["evidence_terms"],
        })
    dedupe_removed = 0
    deduped_before_limit = 0
    for direction in result:
        # Event-cluster dedupe: two headlines are near-duplicates when their
        # same named anchor plus at least three shared normalized headline tokens
        # and Jaccard similarity >= 0.30. Keep the latest item in a cluster.
        def headline_tokens(item):
            return _tokens(item.get("headline", ""))

        ranked = sorted(
            result[direction],
            key=lambda item: (item["published_at"], item["link_score"]),
            reverse=True,
        )
        deduped = []
        for item in ranked:
            item_tokens = headline_tokens(item)
            duplicate = False
            for kept in deduped:
                kept_tokens = headline_tokens(kept)
                union = item_tokens | kept_tokens
                similarity = len(item_tokens & kept_tokens) / len(union) if union else 0.0
                item_anchor = (item.get("evidence_terms") or [None])[0]
                kept_anchor = (kept.get("evidence_terms") or [None])[0]
                same_anchor = bool(item_anchor and item_anchor == kept_anchor)
                if same_anchor and len(item_tokens & kept_tokens) >= 3 and similarity >= 0.30:
                    duplicate = True
                    break
            if not duplicate:
                deduped.append(item)
        dedupe_removed += len(ranked) - len(deduped)
        deduped_before_limit += len(deduped)
        deduped.sort(key=lambda item: (item["link_score"], item["published_at"]), reverse=True)
        result[direction] = deduped[:max(0, min(3, int(limit)))]
    if not include_meta:
        return result
    returned = result["upstream"] + result["downstream"]
    meta = {
        "candidate_count": sum(1 for candidate in candidates if _text(candidate, "id") != current_id),
        "eligible_link_count_before_dedupe": len(accepted),
        "event_duplicates_removed": dedupe_removed,
        "deduped_link_count_before_limit": deduped_before_limit,
        "returned_link_count": len(returned),
        "returned_topic_links": sum(1 for item in returned if item["link_type"] == "topic"),
        "returned_causal_links": 0,
        "returned_evidence_chains": 0,
        "rejected_by_reason": rejected,
    }
    if not candidates:
        meta["rejected_by_reason"]["no_candidates_in_retention_window"] = 1
    return result, meta

