"""Editorial pattern validation and evidence-gated story relationships for Wordds."""
import html
import re
import json

PATTERN_IDS = {"your_money","gain_vs_lose","hidden_reason","big_vs_small","number_shock","what_next","mistake_fall","secret_winner","plain_update"}
BANNED_HEADLINE_TERMS = re.compile(r"\b(?:MPC|YoY|PLI|bps|basis points|GDP|NBFCs?|NPA|LTV|GCCs?|FPI|CPI|WPI|EBITDA|PAT|Q[1-4]|FY\d{2})\b", re.I)
BANNED_HOOKS = re.compile(r"\b(?:you won't believe|unbelievable|shocking|mind[- ]blowing)\b", re.I)
GENERIC_LINES = ("investors will watch closely","remains to be seen","only time will tell","significant development")
STOPWORDS = {"about","after","again","also","amid","among","and","are","around","because","been","before","being","between","both","but","could","does","down","during","each","from","have","into","just","more","most","much","must","near","over","same","says","said","some","such","than","that","their","them","then","there","these","they","this","those","through","under","until","very","was","were","what","when","where","which","while","will","with","would","your","company","companies","business","businesses","report","according","year","years","today","latest","news","new","old","one","two","three","first","second","third","quarter","quarterly","percent","per","cent"}
STOPWORDS.update({"the","for","you","its","has","had","can","may","not","all","out","off","get","got","use","used","via","how","why","who","also","than","into","onto","per","any","our","his","her","their","there","then","here","been","being","does","did","will","would","could","should","might","must","a","an","is","it","on","in","at","to","of","by","as","from","or","if","so","up","down","over","under","after","before","during","about","around","between","through","while","within","without","than","both","each","few","many","most","some","such","same","other","another","more","less","much","very","own","only","just","now","new","old","first","last","next","back","again","still","even","also","said","says","say","according","reported","reports","reporting","news","story","stories","article","articles","bank","banks","lender","lenders","financial","finance","market","markets","stock","stocks","share","shares","investor","investors","economy","economic","growth","sector","industry","rate","rates"})
GENERIC_RELEVANCE_TERMS = {"loan","price","payment","borrower","consumer","interest","rate","cost","fee","credit","debt","money","bank","lender","finance","financial","market","stock","share","investor","economy","economic","growth","sector","industry","company","business","risk","pressure","impact","affect","regulatory","relief"}
CAUSE_MARKERS = ("because","due to","driven by","prompted by","caused by","as a result","price fall","falling prices","falling gold prices","price correction","shortage","squeeze")
EFFECT_MARKERS = ("risk","raise","raising","increase","increasing","pressure","impact","affect","could lead","will lead","result in","relief","response","sought","seeks","suspend","suspended")


def plain_pattern_metadata(hook_headline=""):
    return {"pattern":"plain_update","hook_headline":hook_headline,"what":None,"why":None,"gains":None,"loses":None,"what_next":None,"source_sides_present":False}


def _clean_optional(value, limit=280):
    if not isinstance(value, str):
        return None
    value = re.sub(r"\s+", " ", value).strip()
    return value[:limit] or None


def _source_supports(field_value, source_text):
    """Conservatively keep a gain/loss only when its key terms appear in source text."""
    field_terms = _tokens(field_value)
    source_terms = _tokens(source_text)
    if len(field_terms) < 2:
        return False
    overlap = len(field_terms & source_terms)
    return overlap >= 2 and overlap / len(field_terms) >= 0.5


def parse_pattern_output(raw, title, summary_validator, source_text=""):
    """Validate one structured LLM response; invalid pattern data degrades to a plain card."""
    payload = raw if isinstance(raw, dict) else None
    if payload is None and isinstance(raw, str):
        try:
            decoded = json.loads(raw.strip())
            payload = decoded if isinstance(decoded, dict) else None
        except (ValueError, TypeError):
            payload = None
    if payload is None:
        summary = summary_validator(raw, title)
        return (summary, plain_pattern_metadata()) if summary else None
    summary = summary_validator(payload.get("summary_60"), title)
    if not summary or any(line in summary.casefold() for line in GENERIC_LINES):
        return None
    pattern = str(payload.get("pattern") or "").strip().casefold()
    hook = _clean_optional(payload.get("hook_headline"), 180) or ""
    if pattern not in PATTERN_IDS:
        return summary, plain_pattern_metadata()
    hook_numbers = set(re.findall(r"\d[\d,]*(?:\.\d+)?", hook))
    summary_numbers = set(re.findall(r"\d[\d,]*(?:\.\d+)?", summary))
    directional_claim = re.search(r"\b(?:fall|fell|drop|dropped|decline|declined)\b", hook, re.I)
    summary_has_decline = re.search(r"\b(?:fall|fell|drop|dropped|decline|declined|lower)\b", summary, re.I)
    upward_claim = re.search(r"\b(?:jump|rise|rose|increase|increased|higher)\b", hook, re.I)
    summary_has_increase = re.search(r"\b(?:jump|rise|rose|increase|increased|higher)\b", summary, re.I)
    hook_valid = bool(hook) and len(hook.split()) <= 18 and not BANNED_HEADLINE_TERMS.search(hook) and not BANNED_HOOKS.search(hook) and hook_numbers.issubset(summary_numbers) and not (directional_claim and not summary_has_decline) and not (upward_claim and not summary_has_increase)
    if pattern == "plain_update":
        return summary, plain_pattern_metadata(hook if hook_valid else "")
    if not hook_valid:
        return summary, plain_pattern_metadata()
    sides_declared = payload.get("source_sides_present") is True
    raw_gains, raw_loses = _clean_optional(payload.get("gains")), _clean_optional(payload.get("loses"))
    gains = raw_gains if sides_declared and raw_gains and _source_supports(raw_gains, source_text) else None
    loses = raw_loses if sides_declared and raw_loses and _source_supports(raw_loses, source_text) else None
    if pattern == "gain_vs_lose" and not (gains and loses):
        return summary, plain_pattern_metadata()
    return summary, {
        "pattern": pattern, "hook_headline": hook,
        "what": _clean_optional(payload.get("what")),
        "why": _clean_optional(payload.get("why")),
        "gains": gains, "loses": loses,
        "what_next": _clean_optional(payload.get("what_next")),
        "source_sides_present": bool(gains or loses),
    }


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


def _direction(current, candidate):
    current_date, candidate_date = _date_key(current), _date_key(candidate)
    if not current_date or not candidate_date or current_date == candidate_date:
        return None
    current_text = " ".join(_text(current, k) for k in ("headline","summary_60","content")).casefold()
    candidate_text = " ".join(_text(candidate, k) for k in ("headline","summary_60","content")).casefold()
    if candidate_date < current_date and (any(m in current_text for m in CAUSE_MARKERS)
                                           or any(m in candidate_text for m in CAUSE_MARKERS)):
        return "upstream"
    if candidate_date > current_date and (any(m in current_text for m in EFFECT_MARKERS)
                                           or any(m in candidate_text for m in EFFECT_MARKERS)):
        return "downstream"
    return None


def score_relevant_link(current, candidate):
    """Return a directional link only when entity/sector/topic evidence is strong enough."""
    current_text = " ".join(_text(current,k) for k in ("headline","summary_60","content"))
    candidate_text = " ".join(_text(candidate,k) for k in ("headline","summary_60","content"))
    shared_terms = _tokens(current_text) & _tokens(candidate_text)
    shared_entities = _title_entities(_text(current,"headline")) & _title_entities(_text(candidate,"headline"))
    current_body = " ".join(_text(current,k) for k in ("summary_60","content")).casefold()
    candidate_body = " ".join(_text(candidate,k) for k in ("summary_60","content")).casefold()
    explicit_entities = {entity for entity in shared_entities if entity in current_body and entity in candidate_body}
    specific_terms = shared_terms - GENERIC_RELEVANCE_TERMS
    same_subcategory = bool(_text(current,"rss_subcategory_slug") and _text(current,"rss_subcategory_slug") == _text(candidate,"rss_subcategory_slug"))
    if explicit_entities:
        score, evidence = 0.90, "shared named entity explicitly present in both article bodies/summaries"
    elif same_subcategory and len(specific_terms) >= 3:
        score, evidence = 0.68, "same subcategory plus at least three specific source-text terms"
    else:
        return None
    direction = _direction(current, candidate)
    if not direction:
        return None
    topic_terms = [term for term in ("gold", "nbfc", "collateral", "asset", "mortgage", "housing", "liquidity", "tax", "jobs", "hiring", "oil") if term in specific_terms][:2]
    if not topic_terms:
        topic_terms = sorted(specific_terms)[:2]
    topic = " and ".join(topic_terms) if topic_terms else "this topic"
    if "gold" in shared_terms and "loan" in shared_terms:
        reason = ("Earlier coverage shows how falling gold prices pressure gold-loan lenders."
                  if direction == "upstream"
                  else "Later coverage shows lenders asking the RBI for gold-loan relief.")
    else:
        reason = (f"Earlier coverage adds context on {topic} before this update."
                  if direction == "upstream"
                  else f"Later coverage follows the same {topic} issue.")

    return {"direction":direction,"score":round(score,2),"evidence":evidence,"curiosity_reason":reason}


def build_relevant_news(current, candidates, limit=3):
    """Build at most three evidence-backed items in each direction."""
    result = {"upstream":[],"downstream":[]}
    current_id = _text(current,"id")
    for candidate in candidates:
        if _text(candidate,"id") == current_id:
            continue
        link = score_relevant_link(current,candidate)
        if not link:
            continue
        result[link["direction"]].append({
            "id":candidate.get("id"),"headline":_text(candidate,"headline"),
            "hook_headline":_text(candidate,"hook_headline") or _text(candidate,"headline"),
            "curiosity_reason":link["curiosity_reason"],
            "published_at":_text(candidate,"published_at") or _text(candidate,"created_at"),
            "category_name":_text(candidate,"category_name"),"category_slug":_text(candidate,"rss_category_slug"),
            "link_score":link["score"],"link_evidence":link["evidence"],
        })
    for direction in result:
        result[direction].sort(key=lambda x:x["published_at"],reverse=(direction=="upstream"))
        result[direction]=result[direction][:max(0,min(3,int(limit)))]
    return result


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
