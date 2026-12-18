"""Real-time financial news monitoring (System B).

Connectors poll official sources and store normalized events. Only facts
supplied by the source are used: company/ticker come from source fields,
never invented from text. NSE timestamps are Asia/Kolkata local time and are
converted to UTC storage format (YYYY-MM-DD HH:MM:SS, timezone-free UTC),
matching the rest of the app. Source-local timestamp text is preserved in
``published_local``.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import requests

STORAGE_FORMAT = "%Y-%m-%d %H:%M:%S"
IST = timezone(timedelta(hours=5, minutes=30))

NSE_URL = "https://www.nseindia.com/api/corporate-announcements?index=equities"
BSE_XML_URL = "https://www.bseindia.com/xml-data/corpfiling/AnnNewDisp.xml"
BSE_API_URL = (
    "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
    "?strCat=-1&strPrevDate=&strScripCode=&strSearchText=&strFromDt=&strToDt=&strTypes=CL&strScripId=&section=MjA%3D"
)
RBI_LIST_URL = "https://www.rbi.org.in/Scripts/PressReleases.aspx"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 BusinessNewsAppFinancialMonitor/0.1"
)

# Keep this DDL in sync with database.py init_db().
FINANCIAL_EVENTS_DDL = """
CREATE TABLE IF NOT EXISTS financial_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedupe_key TEXT UNIQUE NOT NULL,
    source TEXT,
    headline TEXT,
    company_name TEXT,
    ticker TEXT,
    sector TEXT,
    event_category TEXT,
    description TEXT,
    source_url TEXT,
    published_at TEXT,
    published_local TEXT,
    detected_at TEXT,
    processed_at TEXT,
    relevance_score INTEGER DEFAULT 0,
    urgency TEXT DEFAULT 'NORMAL',
    latency_seconds INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
"""

# (category, keywords, base urgency) — first matching category wins.
EVENT_RULES: List[Tuple[str, List[str], str]] = [
    ("insolvency_bankruptcy", ["insolvency", "bankruptcy", "liquidation"], "CRITICAL"),
    ("regulatory_action", ["sebi order", "penalty", "monetary penalty", "banned", "suspension", "delisting"], "CRITICAL"),
    ("earnings", ["financial result", "earnings", "quarterly result", "profit", "revenue"], "HIGH"),
    ("merger_acquisition", ["acquisition", "merger", "takeover", "buyout", "stake sale"], "HIGH"),
    ("contract_order", ["order win", "work order", "contract awarded", "letter of intent", "loa"], "HIGH"),
    ("investment_fundraising", ["fundraising", "qip", "rights issue", "allotment", "ipo"], "HIGH"),
    ("dividend_buyback", ["dividend", "buyback", "bonus issue", "stock split"], "NORMAL"),
    ("management_change", ["resignation", "appointed as", "chief executive", "chief financial officer"], "NORMAL"),
    ("litigation", ["lawsuit", "arbitration", "tribunal order", "court order"], "HIGH"),
    ("macro_policy", ["repo rate", "rbi", "inflation", "gdp", "fiscal deficit", "budget"], "HIGH"),
    ("corporate_action", ["board meeting", "record date", "annual general meeting", "agm", "egm", "special trading window"], "NORMAL"),
]

CRITICAL_TERMS = [
    "fraud", "default", "banned", "bankruptcy", "insolvency", "delisting",
    "freeze", "stop trading", "suspension", "sebi order", "penalty",
]
SURPRISE_TERMS = ["loss", "miss", "plunge", "guidance cut", "profit alert", "downturn"]


def ensure_table(conn) -> None:
    conn.execute(FINANCIAL_EVENTS_DDL)
    # Indexed newest-first reads keep the events panel responsive as rows grow.
    conn.execute("CREATE INDEX IF NOT EXISTS idx_financial_events_detected ON financial_events(detected_at DESC, id DESC)")
    conn.commit()


def _now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _storage(dt: datetime) -> str:
    return dt.strftime(STORAGE_FORMAT)


def parse_nse_local(value: Any) -> Tuple[str, str]:
    """Parse an NSE IST timestamp -> (UTC storage string, original local text)."""
    raw = str(value or "").strip()
    if not raw:
        return "", ""
    for fmt in ("%d-%b-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            local = datetime.strptime(raw, fmt)
            utc = local.replace(tzinfo=IST).astimezone(timezone.utc).replace(tzinfo=None)
            return _storage(utc), raw
        except ValueError:
            continue
    return "", raw


def classify_event(text: str) -> Tuple[str, str, int]:
    """Return (event_category, urgency, relevance_score) from source text only."""
    lowered = str(text or "").lower()
    matched_keywords = 0
    category = "other"
    urgency = "NORMAL"
    for cat, keywords, base_urgency in EVENT_RULES:
        hits = sum(1 for kw in keywords if kw in lowered)
        if hits:
            category = cat
            urgency = base_urgency
            matched_keywords = hits
            break
    if any(term in lowered for term in CRITICAL_TERMS):
        urgency = "CRITICAL"
    if category == "earnings" and any(term in lowered for term in SURPRISE_TERMS):
        urgency = "CRITICAL"
    score = 10 * matched_keywords
    if category != "other":
        score += 40
    if urgency == "CRITICAL":
        score += 30
    elif urgency == "HIGH":
        score += 15
    return category, urgency, min(100, score)


def normalize_nse_item(item: Dict[str, Any], detected_at: datetime) -> Dict[str, Any]:
    local_raw = item.get("exchdisstime") or item.get("an_dt") or item.get("sort_date") or ""
    published_at, published_local = parse_nse_local(local_raw)
    company = str(item.get("sm_name") or "").strip()
    subject = str(item.get("desc") or "").strip()
    description = str(item.get("attchmntText") or item.get("voiceSummary") or "").strip()
    headline = f"{company}: {subject}" if company and subject else (subject or description[:160])
    text = headline + " " + description
    category, urgency, relevance = classify_event(text)
    latency = None
    if published_at:
        try:
            pub_dt = datetime.strptime(published_at, STORAGE_FORMAT)
            latency = max(0, int((detected_at - pub_dt).total_seconds()))
        except ValueError:
            latency = None
    seq_id = str(item.get("seq_id") or "").strip()
    dedupe_key = f"nse:{seq_id}" if seq_id else f"nse:{item.get('symbol','')}:{item.get('dt','')}"
    return {
        "dedupe_key": dedupe_key,
        "source": "NSE",
        "headline": headline,
        "company_name": company,
        "ticker": str(item.get("symbol") or "").strip(),
        "sector": "" if str(item.get("smIndustry") or "") == "None" else str(item.get("smIndustry") or ""),
        "event_category": category,
        "description": description,
        "source_url": str(item.get("attchmntFile") or "").strip() if str(item.get("attchmntFile") or "") != "None" else "https://www.nseindia.com/companies-listing/corporate-filings-announcements",
        "published_at": published_at,
        "published_local": published_local,
        "detected_at": _storage(detected_at),
        "processed_at": _storage(datetime.now(timezone.utc).replace(tzinfo=None)),
        "relevance_score": relevance,
        "urgency": urgency,
        "latency_seconds": latency,
    }


def _insert_events(conn, events: Iterable[Dict[str, Any]]) -> int:
    before = conn.total_changes
    for event in events:
        conn.execute(
            "INSERT OR IGNORE INTO financial_events "
            "(dedupe_key, source, headline, company_name, ticker, sector, event_category, "
            "description, source_url, published_at, published_local, detected_at, processed_at, "
            "relevance_score, urgency, latency_seconds) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                event["dedupe_key"], event["source"], event["headline"], event["company_name"],
                event["ticker"], event["sector"], event["event_category"], event["description"],
                event["source_url"], event["published_at"], event["published_local"],
                event["detected_at"], event["processed_at"], event["relevance_score"],
                event["urgency"], event["latency_seconds"],
            ],
        )
    conn.commit()
    return conn.total_changes - before


def default_fetch_nse() -> List[Dict[str, Any]]:
    resp = requests.get(
        NSE_URL,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json", "Referer": "https://www.nseindia.com/"},
        timeout=25,
    )
    resp.raise_for_status()
    data = resp.json()
    return list(data) if isinstance(data, list) else []


def poll_nse(conn, fetch_fn: Callable[[], List[Dict[str, Any]]] = default_fetch_nse, detected_at: Optional[datetime] = None) -> Dict[str, Any]:
    ensure_table(conn)
    detected = detected_at or _now_utc()
    try:
        items = fetch_fn()
    except Exception as exc:
        return {"source": "NSE", "ok": False, "fetched": 0, "inserted": 0, "error": f"{type(exc).__name__}: {exc}"}
    events = [normalize_nse_item(item, detected) for item in items]
    inserted = _insert_events(conn, events)
    return {"source": "NSE", "ok": True, "fetched": len(items), "inserted": inserted, "error": ""}


def _bse_fetch_default() -> List[Dict[str, Any]]:
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*", "Referer": "https://www.bseindia.com/"}
    last_error = ""
    for url in (BSE_XML_URL, BSE_API_URL):
        resp = requests.get(url, headers=headers, timeout=25)
        if resp.status_code != 200:
            last_error = f"{url} HTTP {resp.status_code}"
            continue
        try:
            root = ET.fromstring(resp.content)
        except Exception:
            continue
        items = []
        for node in root.iter("item"):
            def val(tag):
                child = node.find(tag)
                return (child.text or "").strip() if child is not None and child.text else ""
            items.append({
                "headline": val("title"),
                "description": val("description"),
                "source_url": val("link"),
                "published_local": val("pubDate"),
                "company_name": val("company"),
                "ticker": val("scripcode"),
            })
        if items:
            return items
        last_error = f"{url} returned no items"
    raise RuntimeError(last_error or "BSE endpoints returned no data")


def poll_bse(conn, fetch_fn: Callable[[], List[Dict[str, Any]]] = _bse_fetch_default, detected_at: Optional[datetime] = None) -> Dict[str, Any]:
    ensure_table(conn)
    detected = detected_at or _now_utc()
    try:
        items = fetch_fn()
    except Exception as exc:
        return {"source": "BSE", "ok": False, "fetched": 0, "inserted": 0, "error": f"{type(exc).__name__}: {exc}"}
    events = []
    for idx, item in enumerate(items):
        headline = str(item.get("headline") or "").strip()
        if not headline:
            continue
        text = headline + " " + str(item.get("description") or "")
        category, urgency, relevance = classify_event(text)
        events.append({
            "dedupe_key": f"bse:{item.get('ticker','')}:{idx}:{headline[:80]}:{item.get('published_local','')}",
            "source": "BSE",
            "headline": headline,
            "company_name": str(item.get("company_name") or ""),
            "ticker": str(item.get("ticker") or ""),
            "sector": "",
            "event_category": category,
            "description": str(item.get("description") or ""),
            "source_url": str(item.get("source_url") or ""),
            "published_at": "",
            "published_local": str(item.get("published_local") or ""),
            "detected_at": _storage(detected),
            "processed_at": _storage(_now_utc()),
            "relevance_score": relevance,
            "urgency": urgency,
            "latency_seconds": None,
        })
    inserted = _insert_events(conn, events)
    return {"source": "BSE", "ok": True, "fetched": len(items), "inserted": inserted, "error": ""}


def _rbi_fetch_default() -> List[Dict[str, Any]]:
    resp = requests.get(RBI_LIST_URL, headers={"User-Agent": USER_AGENT}, timeout=25)
    resp.raise_for_status()
    links = re.findall(
        r'<a[^>]+href="([^"]*ReleaseUserView\.aspx\?Id=\d+[^"]*)"[^>]*>(.*?)</a>',
        resp.text, flags=re.S | re.I,
    )
    items = []
    for href, title_html in links:
        title = re.sub(r"<[^>]+>", "", title_html).strip()
        url = href if href.startswith("http") else "https://www.rbi.org.in/Scripts/" + href.split("/")[-1]
        if title:
            items.append({"headline": title, "source_url": url, "description": ""})
    if not items:
        raise RuntimeError("no press-release links found on RBI listing page")
    return items


def poll_rbi(conn, fetch_fn: Callable[[], List[Dict[str, Any]]] = _rbi_fetch_default, detected_at: Optional[datetime] = None) -> Dict[str, Any]:
    ensure_table(conn)
    detected = detected_at or _now_utc()
    try:
        items = fetch_fn()
    except Exception as exc:
        return {"source": "RBI", "ok": False, "fetched": 0, "inserted": 0, "error": f"{type(exc).__name__}: {exc}"}
    events = []
    for item in items:
        headline = str(item.get("headline") or "").strip()
        if not headline:
            continue
        category, urgency, relevance = classify_event(headline)
        events.append({
            "dedupe_key": f"rbi:{item.get('source_url','')}",
            "source": "RBI",
            "headline": headline,
            "company_name": "",
            "ticker": "",
            "sector": "",
            "event_category": category,
            "description": str(item.get("description") or ""),
            "source_url": str(item.get("source_url") or ""),
            "published_at": "",
            "published_local": "",
            "detected_at": _storage(detected),
            "processed_at": _storage(_now_utc()),
            "relevance_score": relevance,
            "urgency": urgency,
            "latency_seconds": None,
        })
    inserted = _insert_events(conn, events)
    return {"source": "RBI", "ok": True, "fetched": len(items), "inserted": inserted, "error": ""}


def poll_all(conn, fetchers: Optional[Dict[str, Callable[[], List[Dict[str, Any]]]]] = None) -> List[Dict[str, Any]]:
    """Poll every financial source once. One source failing never blocks others."""
    fetchers = fetchers or {}
    detected = _now_utc()
    results = [
        poll_nse(conn, fetch_fn=fetchers.get("NSE", default_fetch_nse), detected_at=detected),
        poll_bse(conn, fetch_fn=fetchers.get("BSE", _bse_fetch_default), detected_at=detected),
        poll_rbi(conn, fetch_fn=fetchers.get("RBI", _rbi_fetch_default), detected_at=detected),
    ]
    return results
