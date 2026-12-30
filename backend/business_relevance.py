"""Deterministic business-news relevance gate.

The RSS taxonomy classifies topics; it is not a publication allowlist. This
module applies the product's narrower business-news scope before persistence.
"""
import re

BUSINESS_CATEGORY_SLUGS = frozenset({
    "business-economy",
    "markets-finance",
    "technology",
    "india-national",
    "world-international",
})

# Headline-only exclusions are intentionally narrow and evidence-derived.
# They prevent broad description keywords (for example "AI" or "market") from
# promoting entertainment, personal lifestyle, travel reviews and consumer
# how-to articles into the business feed.
_NON_BUSINESS_HEADLINE_PATTERNS = (
    r"^\s*\d+\s+things\s+to\s+know\s+about\b",
    r"^\s*how\s+to\b",
    r"\bcomedian\b",
    r"\bcampervan\b",
    r"\b(?:movie|movies|film|cinema|box office|West End|Harry Potter|Jumanji|Dune)\b",
    r"\b(?:actor|actress|star)\b.*\b(?:concert|series|controversy|controversial|producer|cast)\b",
    r"\bmockumentary\b",
    r"\bI\s+(?:ranked|paid|moved|spend|spent)\b",
    r"\bmy kids\b.*\bhobbies\b",
    r"\betiquette experts\b",
    r"\bfast-food\b.*\b(?:ranked|ranking|cheeseburger)\b",
    r"\b(?:travel on|travelled on|traveled on)\b.*\b(?:business class|roomette|Amtrak)\b",
    r"\bmade me rethink\b",
    r"\blooked like before\b",
    r"\bpresidents?\s+conducted\s+military\s+operations\b",
    r"\bstray animals\b",
)

_COMPILED_EXCLUSIONS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in _NON_BUSINESS_HEADLINE_PATTERNS)
_UNCATEGORIZED_BUSINESS_SIGNAL = re.compile(
    r"\\b(?:ceo|cfo|company|companies|firm|firms|corporate|employee|employees|"
    r"client|clients|founder|co-founder|revenue|earnings|profit|sales|shareholders?|"
    r"merger|acquisition|workforce|enterprise|retailer|retail)\\b",
    re.IGNORECASE,
)


def business_relevance_reason(title, classification):
    """Return a stable rejection reason, or None when the story is in scope."""
    category = str((classification or {}).get("category_slug") or "").strip().casefold()
    headline = str(title or "").strip()
    if category == "uncategorized" and _UNCATEGORIZED_BUSINESS_SIGNAL.search(headline):
        category = "business-economy"
    if category not in BUSINESS_CATEGORY_SLUGS:
        return "category_not_business_scope"
    if any(pattern.search(headline) for pattern in _COMPILED_EXCLUSIONS):
        return "non_business_headline"
    return None


def is_business_relevant(title, classification):
    return business_relevance_reason(title, classification) is None
