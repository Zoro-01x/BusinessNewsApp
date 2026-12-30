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
