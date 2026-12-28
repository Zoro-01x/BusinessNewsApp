"""Editorial pattern validation and evidence-gated story relationships for Wordds."""
import difflib
import html
import re
import json

from editorial_quality import classify_business_feed, has_caveat_ending, is_speculation_or_ad

PATTERN_IDS = {"your_money","gain_vs_lose","hidden_reason","big_vs_small","number_shock","what_next","mistake_fall","secret_winner","plain_update"}
BANNED_HEADLINE_TERMS = re.compile(r"\b(?:MPC|YoY|PLI|bps|basis points|GDP|NBFCs?|NPA|LTV|FPI|CPI|WPI|EBITDA|PAT|Q[1-4]|FY\d{2})\b", re.I)
BANNED_HOOKS = re.compile(r"\b(?:you won't believe|unbelievable|shocking|mind[- ]blowing|here's why|here is why|what you need to know|everything you need to know|a look at)\b", re.I)
GENERIC_LINES = ("investors will watch closely","remains to be seen","only time will tell","significant development")
STOPWORDS = {"about","after","again","also","amid","among","and","are","around","because","been","before","being","between","both","but","could","does","down","during","each","from","have","into","just","more","most","much","must","near","over","same","says","said","some","such","than","that","their","them","then","there","these","they","this","those","through","under","until","very","was","were","what","when","where","which","while","will","with","would","your","company","companies","business","businesses","report","according","year","years","today","latest","news","new","old","one","two","three","first","second","third","quarter","quarterly","percent","per","cent"}
STOPWORDS.update({"the","for","you","its","has","had","can","may","not","all","out","off","get","got","use","used","via","how","why","who","also","than","into","onto","per","any","our","his","her","their","there","then","here","been","being","does","did","will","would","could","should","might","must","a","an","is","it","on","in","at","to","of","by","as","from","or","if","so","up","down","over","under","after","before","during","about","around","between","through","while","within","without","than","both","each","few","many","most","some","such","same","other","another","more","less","much","very","own","only","just","now","new","old","first","last","next","back","again","still","even","also","said","says","say","according","reported","reports","reporting","news","story","stories","article","articles","bank","banks","lender","lenders","financial","finance","market","markets","stock","stocks","share","shares","investor","investors","economy","economic","growth","sector","industry","rate","rates"})
GENERIC_RELEVANCE_TERMS = {"loan","price","payment","borrower","consumer","interest","rate","cost","fee","credit","debt","money","bank","lender","finance","financial","market","stock","share","investor","economy","economic","growth","sector","industry","company","business","risk","pressure","impact","affect","regulatory","relief"}
CAUSE_MARKERS = ("because","due to","driven by","prompted by","caused by","as a result","price fall","falling prices","falling gold prices","price correction","shortage","squeeze")
EFFECT_MARKERS = ("risk","raise","raising","increase","increasing","pressure","impact","affect","could lead","will lead","result in","relief","response","sought","seeks","suspend","suspended")


def plain_pattern_metadata(hook_headline="", hook_rejection_reason=""):
    return {
        "pattern": "plain_update", "hook_headline": hook_headline,
        "hook_rejection_reason": hook_rejection_reason,
        "what": None, "why": None, "gains": None, "loses": None,
        "what_next": None, "source_sides_present": False,
    }


def _clean_optional(value, limit=280):
    if not isinstance(value, str):
        return None
    value = re.sub(r"\s+", " ", value).strip()
    return value[:limit] or None


def _normalized_numbers(value):
    found = set()
    pattern = r"(?<![A-Za-z0-9])(?:[$₹€£]\s*)?(\d[\d,]*(?:\.\d+)?)"
    for match in re.finditer(pattern, str(value or "")):
        found.add(match.group(1).replace(",", ""))
    return found


def _named_hook_terms(value):
    generic = {
        "housing", "homeowners", "waitress", "waitresses", "banks", "bank",
        "gold", "grocery", "bullock", "cart", "why", "what", "when", "how",
        "your", "the", "a", "an", "us", "it", "oct", "nov", "dec", "jan",
        "feb", "mar", "apr", "jun", "jul", "aug", "sep",
    }
    terms = re.findall(r"\b[A-Z][A-Za-z0-9&.'’-]*\b|\b[A-Z]{2,}\b", str(value or ""))
    result = set()
    for term in terms:
        normalized = re.sub(r"['’]s$", "", term.strip(".'’").casefold())
        if normalized not in generic and len(normalized) >= 2:
            result.add(normalized)
    return result


def _modality_preservation_reason(claim, source):
    """Do not turn a conditional/possible source proposition into an assertion."""
    claim_sentences = [
        part.strip() for part in re.split(r"(?<=[.!?])\s+", str(claim or ""))
        if part.strip()
    ]
    source_sentences = [
        part.strip() for part in re.split(r"(?<=[.!?])\s+", str(source or ""))
        if part.strip()
    ]
    source_modal_patterns = (
        ("could", re.compile(r"\bcould\b", re.I), re.compile(r"\bcould\b", re.I)),
        ("may", re.compile(r"\bmay\b", re.I), re.compile(r"\bmay\b", re.I)),
        ("might", re.compile(r"\bmight\b", re.I), re.compile(r"\bmight\b", re.I)),
        ("possibility", re.compile(r"\b(?:possible|possibility|potential(?:ly)?)\b", re.I),
         re.compile(r"\b(?:could|may|might|possible|possibility|potential(?:ly)?)\b", re.I)),
    )
    for source_sentence in source_sentences:
        source_terms = set(re.findall(r"[a-z]{4,}", source_sentence.casefold()))
        for label, source_pattern, claim_pattern in source_modal_patterns:
            if not source_pattern.search(source_sentence):
                continue
            matching_claims = []
            for claim_sentence in claim_sentences:
                claim_terms = set(re.findall(r"[a-z]{4,}", claim_sentence.casefold()))
                if len(source_terms & claim_terms) >= 2:
                    matching_claims.append(claim_sentence)
            for matching_claim in matching_claims:
                if not claim_pattern.search(matching_claim):
                    return f"modality_downgrade_or_omission:{label}"
    return None



def validate_factual_claims(text, source_text):
    """Reject unsupported numbers, comparison scope/direction, and causal upgrades."""
    claim = str(text or "")
    source = str(source_text or "")

    metric_patterns = (
        ("deposits", r"\bdeposits?\s+(?:contracted|fell|rose|increased|grew|declined)\s+by\s+(?:[$₹€£]\s*)?(\d[\d,]*(?:\.\d+)?)"),
        ("credit", r"\bcredit\s+(?:expanded|grew|rose|fell|declined|slowed)\s+(?:by\s+)?(?:[$₹€£]\s*)?(\d[\d,]*(?:\.\d+)?)"),
    )
    for metric, pattern in metric_patterns:
        claim_match = re.search(pattern, claim, re.I)
        source_match = re.search(pattern, source, re.I)
        if claim_match and source_match:
            claim_number = claim_match.group(1).replace(",", "")
            source_number = source_match.group(1).replace(",", "")
            if claim_number != source_number:
                return False, f"contradicted_number:{metric}:{claim_number}!={source_number}"

    comparison = re.compile(
        r"\b(?:more than|more homes|more homeowners|own more|owns more|homeownership|less than|higher than|lower than|compared with|compared to|"
        r"surpass(?:ed|es)?|outpaced|record|largest|smallest|highest|lowest|"
        r"first time|twice|three times|four times|times as many|weakest|slowest|"
        r"strongest|fastest|versus|vs\.?)\b",
        re.I,
    )
    if comparison.search(claim):
        addition_numbers = {
            value.replace(",", "")
            for value in re.findall(
                r"\b(?:added|gained)\s+([\d,]+)\s+(?:new\s+)?homeowners?\b",
                source, re.I,
            )
        }
        claim_numbers = _normalized_numbers(claim)
        total_comparison = bool(re.search(
            r"\b(?:own more|owns more|surpass(?:ed|es)?|total homeownership)\b",
            claim, re.I,
        ))
        explicitly_additions_only = bool(re.search(
            r"\bnot total homeowners?\b", source, re.I
        ))
        source_has_total_counts = bool(re.search(
            r"\b(?:total|overall)\b.{0,35}\bhomeowners?\b|"
            r"\bhomeowner households?\s+(?:to|numbering|at)\b|"
            r"\bhomeownership rate\b",
            source, re.I,
        ))
        if (total_comparison and addition_numbers
                and (explicitly_additions_only or bool(addition_numbers & claim_numbers)
                     or not source_has_total_counts)):
            return False, "comparison_scope_mismatch:additions_not_totals"
        if re.search(r"\brecord\b", claim, re.I) and not re.search(
            r"\b(?:record|highest|largest|most ever|all.time high)\b", source, re.I
        ):
            return False, "unsupported_comparison:record_not_in_source"
        if not comparison.search(source):
            return False, "unsupported_comparison"

    source_numbers = _normalized_numbers(source)
    missing_numbers = sorted(_normalized_numbers(claim) - source_numbers)
    if missing_numbers:
        return False, "unsupported_number:" + ",".join(missing_numbers)

    # Do not upgrade a source's possibility/conditional forecast into an
    # assertive prediction when the same proposition remains modal.
    if re.search(r"\b(?:predicts?|forecasts?|expects?)\b", claim, re.I):
        claim_terms = set(re.findall(r"[a-z]{4,}", claim.casefold()))
        for sentence in re.split(r"(?<=[.!?])\s+", source):
            source_terms = set(re.findall(r"[a-z]{4,}", sentence.casefold()))
            shared_terms = claim_terms & source_terms
            if (len(shared_terms) >= 2
                    and re.search(r"\b(?:possibility|possible|potential|could|may|might)\b", sentence, re.I)
                    and not re.search(r"\b(?:predicts?|forecasts?|expects?)\b", sentence, re.I)):
                return False, "assertive_forecast_exceeds_source_modality"

    strong_cause = re.compile(
        r"\b(?:directly leads? to|causes?|caused|result(?:s|ed) in|led to|"
        r"forces?|forced|drives?|drove|driving|because of|due to|as a result of|"
        r"stem(?:s|med) from|attributed to|resulted from)\b",
        re.I,
    )
    if strong_cause.search(claim):
        source_has_explicit_cause = bool(re.search(
            r"\b(?:because|due to|driven by|prompted by|caused by|as a result|"
            r"led to|resulted in|triggered by|arising from|means? .{0,45}|"
            r"force(?:s|d)? .{0,45} to|driv(?:e|es|en|ing) .{0,45} to|"
            r"push(?:es|ed|ing)? .{0,45} "
            r"(?:toward|to|up|higher)|rais(?:es|ed|ing) .{0,45} (?:risk|cost|pressure)|"
            r"stem(?:s|med) from|attributed to|resulted from)\b",
            source, re.I,
        ))
        source_only_modal = bool(re.search(
            r"\b(?:could|may|might)\b.{0,70}\b(?:make|cause|lead|raise|increase)\w*\b",
            source, re.I,
        ))
        assertive_claim = not bool(re.search(r"\b(?:could|may|might)\b", claim, re.I))
        if source_only_modal and assertive_claim:
            return False, "causal_claim_exceeds_source_modality"
        if not source_has_explicit_cause:
            return False, "causal_claim_not_stated_in_source"
    modality_reason = _modality_preservation_reason(claim, source)
    if modality_reason:
        return False, modality_reason
    return True, "supported"



PROMPT_EXAMPLE_HOOKS = ()


def validate_hook(hook, title, source_text, prompt_examples=PROMPT_EXAMPLE_HOOKS):
    """Validate hook length, jargon, source-backed names/numbers, and headline copying."""
    value = re.sub(r"\s+", " ", str(hook or "")).strip()
    if not value:
        return False, "empty_hook"
    word_count = len(value.split())
    if word_count < 5 or word_count > 16:
        return False, f"length_{word_count}_outside_5_16"
    jargon = BANNED_HEADLINE_TERMS.search(value)
    if jargon:
        return False, "jargon:" + jargon.group(0)
    evidence = " ".join(part for part in (str(title or ""), str(source_text or "")) if part)
    facts_ok, fact_reason = validate_factual_claims(value, evidence)
    if not facts_ok:
        return False, fact_reason
    missing_numbers = sorted(_normalized_numbers(value) - _normalized_numbers(evidence))
    if missing_numbers:
        return False, "unsupported_number:" + ",".join(missing_numbers)
    missing_names = sorted(name for name in _named_hook_terms(value) if name not in evidence.casefold())
    if missing_names:
        return False, "unsupported_name:" + ",".join(missing_names)
    normalized = lambda text: " ".join(re.findall(r"[a-z0-9]+", str(text or "").casefold()))
    hook_normalized, title_normalized = normalized(value), normalized(title)
    hook_terms, title_terms = set(hook_normalized.split()), set(title_normalized.split())
    title_overlap = len(hook_terms & title_terms) / max(1, len(hook_terms))
    if hook_normalized == title_normalized or title_overlap >= 0.82:
        return False, "headline_copy"
    if any(hook_normalized == normalized(example) for example in prompt_examples):
        return False, "prompt_example_copy"
    return True, "accepted"


def _source_supports(field_value, source_text):
    """Conservatively keep a gain/loss only when its key terms appear in source text."""
    field_terms = _tokens(field_value)
    source_terms = _tokens(source_text)
    if len(field_terms) < 2:
        return False
    overlap = len(field_terms & source_terms)
    return overlap >= 2 and overlap / len(field_terms) >= 0.5


def parse_pattern_output(raw, title, summary_validator, source_text="", source_url=""):
    """Validate one structured LLM response; invalid pattern data degrades to a plain card."""
    payload = raw if isinstance(raw, dict) else None
    if payload is None and isinstance(raw, str):
        cleaned = raw.strip()
        cleaned = re.sub(r"^\s*\x60{3}(?:json)?\s*|\s*\x60{3}$", "", cleaned, flags=re.I)
        try:
            decoded = json.loads(cleaned)
            payload = decoded if isinstance(decoded, dict) else None
        except (ValueError, TypeError):
            payload = None
    if payload is None:
        summary = summary_validator(raw, title)
        if not summary:
            return None
        facts_ok, _reason = validate_factual_claims(summary, source_text)
        return (summary, plain_pattern_metadata()) if facts_ok else None

    summary = summary_validator(payload.get("summary_60"), title)
    if not summary or any(line in summary.casefold() for line in GENERIC_LINES):
        return None
    if has_caveat_ending(summary) and not is_speculation_or_ad(title, source_text, source_url):
        return None
    summary_ok, _summary_reason = validate_factual_claims(summary, source_text)
    if not summary_ok:
        return None

    pattern = str(payload.get("pattern") or "").strip().casefold()
    hook = _clean_optional(payload.get("hook_headline"), 180) or ""
    hook_valid, hook_reason = validate_hook(hook, title, source_text)
    if pattern not in PATTERN_IDS or pattern == "plain_update":
        reason = hook_reason if not hook_valid else ("plain_update_pattern" if hook else "empty_hook")
        return summary, plain_pattern_metadata("", reason)
    if not hook_valid:
        return summary, plain_pattern_metadata("", hook_reason)

    sides_declared = payload.get("source_sides_present") is True
    raw_gains, raw_loses = _clean_optional(payload.get("gains")), _clean_optional(payload.get("loses"))
    gains = raw_gains if sides_declared and raw_gains and _source_supports(raw_gains, source_text) else None
    loses = raw_loses if sides_declared and raw_loses and _source_supports(raw_loses, source_text) else None
    if pattern == "gain_vs_lose" and not (gains and loses):
        return summary, plain_pattern_metadata("", "unsupported_gain_or_loss")
    return summary, {
        "pattern": pattern, "hook_headline": hook,
        "hook_rejection_reason": None,
        "what": _clean_optional(payload.get("what")),
        "why": _clean_optional(payload.get("why")),
        "gains": gains, "loses": loses,
        "what_next": _clean_optional(payload.get("what_next")),
        "source_sides_present": bool(gains and loses),
    }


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


def _named_entities(story):
    """Extract conservative proper-name phrases from headline and summary only."""
    text = " ".join((_text(story, "headline"), _text(story, "summary_60")))
    found = set()
    for match in re.findall(
        r"\b(?:[A-Z][A-Za-z0-9&.'’()-]*)(?:\s+[A-Z][A-Za-z0-9&.'’()-]*){0,3}\b",
        text,
    ):
        normalized = re.sub(r"[^a-z0-9]+", " ", match.casefold()).strip()
        words = normalized.split()
        if not words or all(word in _ENTITY_STOP for word in words):
            continue
        for word in words:
            if len(word) >= 3 and word not in _ENTITY_STOP:
                found.add(word)
        if len(words) > 1:
            found.add(normalized)
    folded = text.casefold()
    for anchor in _KNOWN_ENTITY_ANCHORS:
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
    shared_entities = sorted(
        current_entities & candidate_entities,
        key=lambda value: (-len(value.split()), -len(value), value),
    )
    if not shared_entities:
        return None

    # Generic keyword overlap, category equality and shared numbers never establish a link.
    selected = None
    direction = None
    rationale = None
    for entity in shared_entities:
        rationale, direction = _relationship_evidence(current, candidate, entity)
        if rationale:
            selected = entity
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
        "link_type": "evidence_chain",
        "score": 0.88 if shared_numbers else 0.85,
        "evidence": rationale + numeric_note + taxonomy_note,
        "evidence_terms": [selected] + shared_numbers[:4],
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
    current_id = _text(current, "id")
    for candidate in candidates:
        if _text(candidate, "id") == current_id:
            continue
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
    for direction in result:
        result[direction].sort(
            key=lambda item: (item["link_score"], item["published_at"]),
            reverse=True,
        )
        result[direction] = result[direction][:max(0, min(3, int(limit)))]
    if not include_meta:
        return result
    returned = result["upstream"] + result["downstream"]
    meta = {
        "candidate_count": sum(1 for candidate in candidates if _text(candidate, "id") != current_id),
        "eligible_link_count_before_limit": len(accepted),
        "returned_link_count": len(returned),
        "returned_topic_links": sum(1 for item in returned if item["link_type"] == "evidence_chain"),
        "returned_causal_links": 0,
        "returned_evidence_chains": sum(1 for item in returned if item["link_type"] == "evidence_chain"),
        "rejected_by_reason": rejected,
    }
    if not candidates:
        meta["rejected_by_reason"]["no_candidates_in_retention_window"] = 1
    return result, meta


def diversify_pattern_order(rows, max_run=2):
    """Mix patterns within each already-prioritized category; never move a category block."""
    if len(rows) < 3:
        return rows
    blocks, block, category_now = [], [], None
    for row in rows:
        try: category = row["rss_category_slug"] or "uncategorized"
        except (KeyError,IndexError,TypeError): category = "uncategorized"
        if block and category != category_now:
            blocks.append(block); block=[]
        category_now=category; block.append(row)
    if block: blocks.append(block)
    output=[]
    for block in blocks:
        pending=list(block); mixed=[]; last=None; run=0
        while pending:
            index=0
            if run >= max_run:
                alternate=next((i for i,row in enumerate(pending) if (_text(row,"pattern") or "plain_update") != last),None)
                if alternate is not None: index=alternate
            row=pending.pop(index); pattern=_text(row,"pattern") or "plain_update"
            run=run+1 if pattern==last else 1; last=pattern; mixed.append(row)
        output.extend(mixed)
    return output
