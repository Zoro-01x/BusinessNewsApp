"""Shared publisher-chrome and duplicated-headline cleanup."""
import re
from difflib import SequenceMatcher


def strip_publisher_navigation(text):
    value = str(text or "")
    value = re.sub(r"(?is)\bSkip Navigation\b.*?\bKey Points\b", " ", value)
    value = re.sub(
        r"(?is)\b(?:WIRED\s+)?Skip to main content\b"
        r"(?:\s+(?:Comment Loader|Save Story|Save this story))*",
        " ",
        value,
    )
    value = re.sub(
        r"(?i)\bMarkets Business Investing Tech Politics\s*&\s*Policy "
        r"Video Watchlist Investing Club PRO Livestream Menu\b",
        " ",
        value,
    )
    value = re.sub(r"(?i)\bToday\s+News\s+View\s+Market\s+Dashboard\b", " ", value)
    value = strip_breadcrumb_boilerplate(value)
    return re.sub(r"\s+", " ", value).strip()


def strip_headline_echo(text, headline):
    value = str(text or "")
    title = str(headline or "").strip()
    title_tokens = re.findall(r"[\w’'-]+", title.casefold())
    value_spans = list(re.finditer(r"[\w’'-]+", value))
    value_tokens = [match.group(0).casefold() for match in value_spans]
    if len(title_tokens) < 7 or len(value_tokens) < 7:
        return value

    best = None
    lower = max(7, len(title_tokens) - 4)
    upper = min(len(value_tokens), len(title_tokens) + 2)
    for count in range(lower, upper + 1):
        ratio = SequenceMatcher(None, title_tokens, value_tokens[:count]).ratio()
        if best is None or ratio > best[0]:
            best = (ratio, count)
    if best and best[0] >= 0.82:
        return value[value_spans[best[1] - 1].end():].lstrip(" \t-:|—–")
    return value


# ---- Breadcrumb / byline boilerplate (Phase 3) ----
# Leaked site-section trails such as
# "Editorial Comment - Business Standard Home / Opinion / <article text>"
# must never reach the summarizer or a stored summary_60.
_CRUMB_SEG = r"[A-Z][\w.'’&()\-]{0,24}(?:\s+(?:[A-Z][\w.'’&()\-]{0,24}|&|\d{1,4}(?:st|nd|rd|th)?)){0,3}"
_CRUMB_SEP = re.compile(r"^\s*(?:" + _CRUMB_SEG + r")\s*(?:/|›|»|\|)\s+")
_HOME_PREFIX = re.compile(r"(?i)^([^.!?]{0,140}?)\bhome\s*(?:/|›|»)\s*")
_HOME_NAV_WORDS = re.compile(r"(?i)editorial|comment|business|standard|news|desk|times|journal|post")
_BYLINE = re.compile(
    r"(?i)^(?:by|written by)\s+[A-Z][\w.'’~-]+(?:\s+(?:[A-Z]\.|[A-Z][\w.'’~-]+)){0,3}\s*[-–—:]\s+"
)


def strip_breadcrumb_boilerplate(text):
    """Strip leading breadcrumb trails and byline prefixes from article text."""
    value = str(text or "")
    home = _HOME_PREFIX.match(value)
    if home and len(home.group(1).split()) <= 10 and _HOME_NAV_WORDS.search(home.group(1)):
        value = value[home.end():]
    stripped = 0
    for _ in range(6):
        match = _CRUMB_SEP.match(value)
        if not match:
            break
        value = value[match.end():]
        stripped += 1
    if stripped:
        # A trailing section label with no separator, e.g. "Opinion / Stocks The company..."
        # Never eat a sentence-starter article: "Opinion / The RBI warned..." keeps "The".
        tail = re.match(
            r"^\s*([A-Z][\w.'’&()-]{0,24})(?:\s+[A-Z][\w.'’&()-]{0,24}){0,2}\s+(?=[A-Z])",
            value,
        )
        if tail and tail.group(1).casefold() not in {"the", "a", "an"}:
            value = value[tail.end():]
    value = _BYLINE.sub("", value, count=1)
    return re.sub(r"\s+", " ", value).strip()


# ---- 60-word QA gate (Phase 3) ----
SUMMARY_GATE_MIN_WORDS = 45
SUMMARY_GATE_MAX_WORDS = 68
_ORPHAN_PRONOUNS = frozenset({
    "he", "she", "they", "it", "his", "her", "their", "its", "him", "them",
})


def summary_gate_reason(text):
    """Return a rejection reason code for a generated summary, or "" if it passes.

    Checks (in order): 45-68 word bounds, orphan-pronoun opener,
    unbalanced straight/curly double quotes, unbalanced parentheses,
    and stray quote/paren fragments such as '") '.
    """
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    if not value:
        return "empty"
    words = value.split()
    if len(words) < SUMMARY_GATE_MIN_WORDS:
        return "word_count_under"
    if len(words) > SUMMARY_GATE_MAX_WORDS:
        return "word_count_over"
    first = re.sub(r"[^a-z']", "", words[0].casefold())
    if first in _ORPHAN_PRONOUNS:
        return "orphan_pronoun"
    if value.count('"') % 2 or value.count("“") != value.count("”"):
        return "unbalanced_quotes"
    if value.count("(") != value.count(")"):
        return "unbalanced_parens"
    if re.search(r'["”]\s*\)|\(\s*\)', value):
        return "stray_fragment"
    return ""
