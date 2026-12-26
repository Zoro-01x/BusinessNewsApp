"""Business-feed eligibility and summary-ending editorial guardrails."""
import re
from urllib.parse import urlsplit

_AD_PATH = re.compile(r"/(?:content/)?(?:specials?|sponsored|partner[-_]content|brand[-_]post|paid[-_]content)(?:/|$)", re.I)
_AD_TEXT = re.compile(r"\b(?:sponsored|advertorial|partner content|paid content|brand post)\b", re.I)
_PERSONAL_FINANCE_ADVICE = re.compile(
    r"\b(?:how to choose|how to pick|best)\b.{0,45}\b(?:personal loan|credit card|loan|emi)\b|"
    r"\b(?:personal loan|credit card)\b.{0,35}\b(?:guide|tips|explained|how to)\b",
    re.I,
)
_SPORTS = re.compile(
    r"\b(?:NFL|NBA|MLB|NHL|FIFA|Premier League|La Liga|IPL|cricket|football|basketball|"
    r"baseball|tennis|golf tournament|referee|quarterback|coach|matchday|world cup)\b",
    re.I,
)
_LIFESTYLE = re.compile(
    r"\b(?:my husband and i|my wife and i|we left .{0,50} for|i moved .{0,50} to|"
    r"we moved .{0,50} to|couple moved .{0,50} to|beach town|retired to|"
    r"living costs? after moving|cost of living after moving)\b",
    re.I,
)
_SPECULATION = re.compile(
    r"\b(?:hypothetical|hypothetically|scenario|speculation|speculative|low probability|"
    r"wild predictions?|what if|imagines?|unlikely scenario)\b",
    re.I,
)
_CAVEAT_ENDING = re.compile(
    r"\b(?:not a confirmed|not confirmed|not announced|not approved|not a guarantee|"
    r"not a typical|not a policy|not a forecast|not a revised|not proof|"
    r"does not mean|doesn't mean|does not explain|doesn't explain|"
    r"the source does not|the report does not|the article does not|"
    r"no timetable|no payment date|not yet approved|not yet a rule change)\b",
    re.I,
)


def classify_business_feed(title="", description="", source_url="", category_slug="", subcategory_slug=""):
    """Return an explicit eligibility decision and reason for the business reader feed."""
    title = str(title or "")
    description = str(description or "")
    url = str(source_url or "")
    path = urlsplit(url).path if url else ""
    subcategory = str(subcategory_slug or "").casefold().replace("_", "-")
    text = f"{title} {description[:1600]}"
    if _AD_PATH.search(path) or _AD_TEXT.search(text):
        return {"eligible": False, "reason": "advertorial", "priority": 99}
    if _PERSONAL_FINANCE_ADVICE.search(title) or ("/specials/" in path.casefold() and re.search(r"\b(?:loan|credit card|emi|insurance)\b", title, re.I)):
        return {"eligible": False, "reason": "personal_finance_advice", "priority": 99}
    if "sport" in subcategory or _SPORTS.search(title):
        return {"eligible": False, "reason": "sports", "priority": 99}
    if _LIFESTYLE.search(title):
        return {"eligible": False, "reason": "lifestyle", "priority": 99}
    return {"eligible": True, "reason": "business_relevant", "priority": None}


def is_business_feed_eligible(title="", description="", source_url="", category_slug="", subcategory_slug=""):
    return bool(classify_business_feed(title, description, source_url, category_slug, subcategory_slug)["eligible"])


def is_speculation_or_ad(title="", source_text="", source_url=""):
    classification = classify_business_feed(title, source_text, source_url)
    return classification["reason"] == "advertorial" or bool(_SPECULATION.search(f"{title} {source_text[:2000]}"))


def has_caveat_ending(summary):
    sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", str(summary or "")).strip())
    return bool(sentences and _CAVEAT_ENDING.search(sentences[-1]))
