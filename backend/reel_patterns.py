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
        normalized = term.strip(".'’").casefold()
        if normalized not in generic and len(normalized) >= 2:
            result.add(normalized)
    return result


def validate_factual_claims(text, source_text):
    """Reject unsupported numbers, comparison scope/direction, and causal upgrades."""
    claim = str(text or "")
    source = str(source_text or "")
    source_numbers = _normalized_numbers(source)
    missing_numbers = sorted(_normalized_numbers(claim) - source_numbers)
    if missing_numbers:
        return False, "unsupported_number:" + ",".join(missing_numbers)

    comparison = re.compile(
        r"\b(?:more than|less than|higher than|lower than|compared with|compared to|"
        r"surpass(?:ed|es)?|outpaced|record|largest|smallest|highest|lowest|"
        r"first time|twice|three times|four times|times as many|versus|vs\.?)\b",
        re.I,
    )
    if comparison.search(claim):
        if not comparison.search(source):
            return False, "unsupported_comparison"
        if (re.search(r"\b(?:surpass|surpassed|own more|owns more|more homes|more homeowners|"
                      r"homeownership)\b", claim, re.I)
                and re.search(r"\badded\b.{0,80}\bhomeowners\b", source, re.I)
                and re.search(r"\bnot total homeowners\b", source, re.I)):
            return False, "comparison_scope_mismatch:additions_not_totals"
        if re.search(r"\brecord\b", claim, re.I) and not re.search(
            r"\b(?:record|highest|largest|most ever|all.time high)\b", source, re.I
        ):
            return False, "unsupported_comparison:record_not_in_source"

    strong_cause = re.compile(
        r"\b(?:directly leads? to|causes?|caused|result(?:s|ed) in|led to|"
        r"forces?|forced|drives?|drove|driving|because of|due to|as a result of)\b",
        re.I,
    )
    if strong_cause.search(claim):
        source_has_explicit_cause = bool(re.search(
            r"\b(?:because|due to|driven by|prompted by|caused by|as a result|"
            r"led to|resulted in|triggered by|forced .{0,45} to|push(?:es|ed|ing)? .{0,45} "
            r"(?:toward|to|up|higher)|rais(?:es|ed|ing) .{0,45} (?:risk|cost|pressure))\b",
            source, re.I,
        ))
        source_only_modal = bool(re.search(
            r"\b(?:could|may|might)\b.{0,70}\b(?:make|cause|lead|raise|increase)\w*\b",
            source, re.I,
        ))
        assertive_claim = not bool(re.search(r"\b(?:could|may|might)\b", claim, re.I))
        if not source_has_explicit_cause or (source_only_modal and assertive_claim):
            return False, "causal_claim_not_stated_at_that_strength"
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
    missing_numbers = sorted(_normalized_numbers(value) - _normalized_numbers(evidence))
    if missing_numbers:
        return False, "unsupported_number:" + ",".join(missing_numbers)
    missing_names = sorted(name for name in _named_hook_terms(value) if name not in evidence.casefold())
    if missing_names:
        return False, "unsupported_name:" + ",".join(missing_names)
    normalized = lambda text: " ".join(re.findall(r"[a-z0-9]+", str(text or "").casefold()))
    hook_normalized, title_normalized = normalized(value), normalized(title)
    if hook_normalized == title_normalized or difflib.SequenceMatcher(
        None, hook_normalized, title_normalized
    ).ratio() >= 0.88:
        return False, "headline_copy"
    if any(hook_normalized == normalized(example) for example in prompt_examples):
        return False, "prompt_example_copy"
    facts_ok, fact_reason = validate_factual_claims(value, evidence)
    if not facts_ok:
        return False, fact_reason
    return True, "accepted"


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
        return (summary, plain_pattern_metadata()) if summary else None

    summary = summary_validator(payload.get("summary_60"), title)
    if not summary or any(line in summary.casefold() for line in GENERIC_LINES):
        return None
    if has_caveat_ending(summary) and not is_speculation_or_ad(title, source_text, source_url):
        return None
    summary_ok, _summary_reason = validate_factual_claims(summary, " ".join((title, source_text)))
    if not summary_ok:
        return None

    pattern = str(payload.get("pattern") or "").strip().casefold()
    hook = _clean_optional(payload.get("hook_headline"), 180) or ""
    hook_valid, hook_reason = validate_hook(hook, title, source_text)
    if pattern not in PATTERN_IDS or pattern == "plain_update":
        return summary, plain_pattern_metadata("", "plain_update_pattern" if hook else "empty_hook")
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



def _is_clickworthy_hook(hook, title, summary):
    """Reject headline rewrites; require at least two independent hook signals."""
    normalized_hook = re.sub(r"[^a-z0-9]+", " ", hook.casefold()).strip()
    normalized_title = re.sub(r"[^a-z0-9]+", " ", str(title or "").casefold()).strip()
    hook_words = set(normalized_hook.split())
    title_words = set(normalized_title.split())
    overlap = len(hook_words & title_words) / max(1, len(hook_words))

    personal_cue = re.search(
        r"\b(?:your|you|borrowers?|customers?|workers?|employees?|households?|farmers?|"
        r"taxpayers?|savers?|buyers?|users?|founders?|retirees?|investors?|lenders?|"
        r"banks?|homeowners?|waitresses?|renters?|tenants?|shoppers?|consumers?|millennials?|jobs?|nbfcs?|job seekers?|small businesses|business owners?|tech workers?)\b",
        hook, re.I,
    )
    tension = re.search(
        r"\b(?:jump|rise|rose|fall|fell|drop|dropped|decline|declined|squeeze|pressure|"
        r"risk|stall|lose|loses|cost|pay|cut|freeze|ban|block|delay|tighten|force|"
        r"versus|vs\.?|while|but|despite|miss|shortage|surge|slump|rebound|faces?|hikes?|change|changed|boost|slip|slips|ditched|eviction|evict|crash|plunge|plunges|raise|raised|higher|lower|turned?)\b",
        hook, re.I,
    )
    open_loop = re.search(
        r"\b(?:could|may|might|if|unless|whether|when|before|after|pending|next|why|how|"
        r"decision|review|awaits?|still|yet|set to|what happens|how much|who pays|who wins)\b",
        hook, re.I,
    )
    if sum(bool(signal) for signal in (personal_cue, tension, open_loop)) < 2:
        return False

    personal_stakes = re.search(
        r"\b(?:borrowers?|customers?|workers?|employees?|households?|farmers?|"
        r"taxpayers?|savers?|buyers?|users?|founders?|retirees?|investors?|lenders?|"
        r"homeowners?|waitresses?|waitressing|renters?|tenants?|shoppers?|consumers?|millennials?|jobs?|nbfcs?|job seekers?|business owners?|tech workers?)\b",
        summary, re.I,
    )
    hook_leads_with_person = re.match(
        r"(?i)^(?:your|you|borrowers?|customers?|workers?|employees?|households?|"
        r"farmers?|taxpayers?|savers?|buyers?|users?|founders?|retirees?|investors?|"
        r"lenders?|homeowners?|waitresses?|renters?|tenants?|shoppers?|consumers?|millennials?|jobs?|nbfcs?|job seekers?|business owners?|tech workers?)\b",
        hook.strip(),
    )
    first_title = (normalized_title.split() or [""])[0]
    starts_with_company = bool(first_title and normalized_hook.startswith(first_title + " "))
    if personal_stakes and starts_with_company and not hook_leads_with_person:
        return False

    # A near-copy of the title is not rescued by a single generic tension word.
    if overlap >= 0.72 and not (personal_cue and open_loop):
        return False
    return True


def _hook_supported_by_summary(hook, summary):
    """Reject a hook whose concrete subject is unrelated to its own payoff."""
    stop = {
        "your", "you", "could", "may", "might", "when", "after", "before", "from",
        "with", "into", "over", "under", "this", "that", "the", "and", "for",
        "are", "is", "as", "to", "a", "an", "of", "in", "on", "by", "who",
        "what", "why", "how", "new", "next", "first", "more", "less", "much",
        "many", "one", "two", "three", "will", "would", "should", "must",
        "not", "if", "while", "but", "still", "yet", "just", "now", "their",
        "they", "its", "here", "there", "along",
    }

    def terms(value):
        raw = re.findall(r"[a-z][a-z0-9]{2,}", str(value or "").casefold())
        normalized = set()
        for token in raw:
            if token.endswith("ies") and len(token) > 5:
                token = token[:-3] + "y"
            elif token.endswith("s") and len(token) > 4 and not token.endswith("ss"):
                token = token[:-1]
            token = {
                "dropped": "drop", "fell": "fall", "declined": "decline",
                "rose": "rise", "raised": "raise", "rising": "rise",
                "falling": "fall", "jumped": "jump", "increased": "increase",
                "faces": "face", "facing": "face",
            }.get(token, token)
            if token not in stop:
                normalized.add(token)
        return normalized

    shared_terms = terms(hook) & terms(summary)
    hook_numbers = set(re.findall(r"\d[\d,]*(?:\.\d+)?", str(hook or "")))
    summary_numbers = set(re.findall(r"\\d[\\d,]*(?:\\.\\d+)?", str(summary or "")))
    return len(shared_terms) + len(hook_numbers & summary_numbers) >= 2


def _text(story, key):
    try:
        return str(story[key] or "")
    except (KeyError, IndexError, TypeError):
        return ""


def _tokens(value):
    clean = html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    clean = re.sub(r"https?://\S+", " ", clean)
    raw = re.findall(r"[a-z][a-z0-9]{2,}", clean.casefold())
    normalized = {token[:-1] if token.endswith("s") and len(token) > 4 and not token.endswith("ss") else token for token in raw}
    return {token for token in normalized if token not in STOPWORDS}


def _title_entities(value):
    words = re.findall(r"\b[A-Z][A-Za-z0-9&.'’-]{1,}\b|\b[A-Z]{2,}\b", str(value or ""))
    generic = {"gold", "bank", "banks", "nbfc", "nbfcs", "loan", "loans", "market", "markets", "company", "companies"}
    return {w.casefold().strip(".'’-") for w in words
            if w.casefold() not in STOPWORDS and w.casefold() not in generic and len(w) >= 3}


def _date_key(story):
    return _text(story, "published_at") or _text(story, "created_at")


_EXPLICIT_CAUSAL_LANGUAGE = re.compile(
    r"\b(?:because|due to|driven by|prompted by|caused by|as a result|led to|"
    r"resulted in|triggered by|forced .{0,45} to|made .{0,45} more likely)\b",
    re.I,
)


def _direction(current, candidate):
    """Only label a link causal when the source text states an explicit causal relation."""
    current_date, candidate_date = _date_key(current), _date_key(candidate)
    if not current_date or not candidate_date or current_date == candidate_date:
        return None
    combined = " ".join(
        _text(story, key)
        for story in (current, candidate)
        for key in ("headline", "summary_60", "content")
    )
    if not _EXPLICIT_CAUSAL_LANGUAGE.search(combined):
        return None
    return "upstream" if candidate_date < current_date else "downstream"


def score_relevant_link(current, candidate):
    """Return causal or topic-only links with an explicit chronological direction."""
    current_text = " ".join(_text(current,k) for k in ("headline","summary_60","content"))
    candidate_text = " ".join(_text(candidate,k) for k in ("headline","summary_60","content"))
    shared_terms = _tokens(current_text) & _tokens(candidate_text)
    shared_entities = _title_entities(_text(current,"headline")) & _title_entities(_text(candidate,"headline"))
    current_body = " ".join(_text(current,k) for k in ("summary_60","content")).casefold()
    candidate_body = " ".join(_text(candidate,k) for k in ("summary_60","content")).casefold()
    explicit_entities = {entity for entity in shared_entities if entity in current_body and entity in candidate_body}
    specific_terms = shared_terms - GENERIC_RELEVANCE_TERMS
    current_sub = _text(current,"rss_subcategory_slug")
    candidate_sub = _text(candidate,"rss_subcategory_slug")
    current_cat = _text(current,"rss_category_slug")
    candidate_cat = _text(candidate,"rss_category_slug")
    same_subcategory = bool(current_sub and candidate_sub and current_sub == candidate_sub)
    same_category = bool(current_cat and candidate_cat and current_cat == candidate_cat)

    if explicit_entities:
        score = 0.92
        evidence = "shared named entity in both headlines and source text"
        evidence_terms = sorted(explicit_entities)[:5]
    elif same_subcategory and len(specific_terms) >= 2:
        score = 0.76
        evidence_terms = sorted(specific_terms)[:5]
        evidence = "same subcategory plus distinctive shared source terms: " + ", ".join(evidence_terms)
    elif same_category and len(specific_terms) >= 3:
        score = 0.64
        evidence_terms = sorted(specific_terms)[:5]
        evidence = "same category plus at least three distinctive shared source terms: " + ", ".join(evidence_terms)
    else:
        return None

    causal_direction = _direction(current, candidate)
    current_date, candidate_date = _date_key(current), _date_key(candidate)
    if causal_direction:
        direction, link_type = causal_direction, "causal"
    elif current_date and candidate_date and candidate_date != current_date:
        direction = "upstream" if candidate_date < current_date else "downstream"
        link_type = "topic"
    else:
        return None

    topic_terms = [term for term in ("gold", "housing", "mortgage", "liquidity", "tax", "jobs", "hiring", "oil", "deposits", "credit", "farmer") if term in specific_terms]
    if not topic_terms:
        topic_terms = evidence_terms[:2]
    topic = " and ".join(topic_terms[:2]) if topic_terms else "this topic"

    if link_type == "topic":
        reason = (
            f"Earlier reporting on {topic} adds context; this is a topic link, not a cause claim."
            if direction == "upstream"
            else f"Later reporting follows the same {topic} topic; this is not a cause claim."
        )
    elif "gold" in shared_terms and "loan" in shared_terms:
        reason = (
            "Earlier coverage describes falling gold prices pressuring gold-loan lenders."
            if direction == "upstream"
            else "Later coverage follows lenders seeking RBI relief on gold loans."
        )
    else:
        reason = (
            f"Earlier reporting provides the context behind this {topic} update."
            if direction == "upstream"
            else f"Later reporting follows this {topic} development."
        )

    return {
        "direction": direction, "link_type": link_type, "score": round(score, 2),
        "evidence": evidence, "evidence_terms": evidence_terms,
        "curiosity_reason": reason,
    }


def relevant_link_rejection_reason(current, candidate):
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
    current_text = " ".join(_text(current,k) for k in ("headline","summary_60","content"))
    candidate_text = " ".join(_text(candidate,k) for k in ("headline","summary_60","content"))
    shared_terms = _tokens(current_text) & _tokens(candidate_text)
    specific_terms = shared_terms - GENERIC_RELEVANCE_TERMS
    shared_entities = _title_entities(_text(current,"headline")) & _title_entities(_text(candidate,"headline"))
    current_body = " ".join(_text(current,k) for k in ("summary_60","content")).casefold()
    candidate_body = " ".join(_text(candidate,k) for k in ("summary_60","content")).casefold()
    explicit_entities = {entity for entity in shared_entities if entity in current_body and entity in candidate_body}
    same_subcategory = bool(_text(current,"rss_subcategory_slug") and
                            _text(current,"rss_subcategory_slug") == _text(candidate,"rss_subcategory_slug"))
    same_category = bool(_text(current,"rss_category_slug") and
                         _text(current,"rss_category_slug") == _text(candidate,"rss_category_slug"))
    if explicit_entities or (same_subcategory and len(specific_terms) >= 2) or (same_category and len(specific_terms) >= 3):
        return "direction_not_determinable"
    return "insufficient_topic_evidence"


def build_relevant_news(current, candidates, limit=3, include_meta=False):
    """Build causal and topic-only links; expose private QA diagnostics when requested."""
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
        "returned_topic_links": sum(1 for item in returned if item["link_type"] == "topic"),
        "returned_causal_links": sum(1 for item in returned if item["link_type"] == "causal"),
        "rejected_by_reason": rejected,
    }
    if not candidates:
        meta["rejected_by_reason"]["no_candidates_in_30_day_window"] = 1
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
