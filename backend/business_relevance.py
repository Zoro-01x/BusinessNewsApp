"""Deterministic business-news relevance gate.

The RSS taxonomy can classify topics from both headline and description, but
description-only keyword matches must never turn an entertainment, lifestyle,
sports, or general-politics headline into business news. Publication relevance
is therefore re-evaluated from the headline itself.
"""
import re

from rss_taxonomy import classify_rss

BUSINESS_CATEGORY_SLUGS = frozenset({
    "business-economy",
    "markets-finance",
    "technology",
    "india-national",
    "world-international",
    "politics-governance",
})

# Headline-only exclusions are evidence-derived and deliberately conservative.
_NON_BUSINESS_HEADLINE_PATTERNS = (
    r"^\s*how\s+to\b",
    r"^\s*quiz\s*:",
    r"\bgolf\b.*\b(?:bahamas|escape|paradise|vacation|holiday)\b",
    r"\b(?:appoint|named|names|hires?)\b.*\bhead coach\b",
    r"\bcomedian\b",
    r"\bcampervan\b",
    r"\b(?:movie|movies|films?|cinema|box office|West End|Harry Potter|Jumanji|Dune)\b",
    r"\b(?:actor|actress|star)\b.*\b(?:concert|series|controversy|controversial|producer|cast)\b",
    r"\b(?:netflix|hbo|disney\+?|prime video|apple tv\+?)\b.*\b(?:series|show|hit|season|episode|streaming)\b",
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
    r"\bpushing through burnout\b",
    r"\bfinancial future faking\b|\bdivorce attorney\b",
)

_COMPILED_EXCLUSIONS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in _NON_BUSINESS_HEADLINE_PATTERNS
)

# Uncategorized corporate stories may be admitted only when the headline
# itself names a concrete business actor, activity, or financial outcome.
_UNCATEGORIZED_BUSINESS_SIGNAL = re.compile(
    r"\b(?:business|manufacturer|manufacturers|supplier|suppliers|equipment|borrowing|"
    r"price|prices|pricing|subscription|subscriptions|inflation|"
    r"ai|artificial intelligence|cyber|cyberattack|hack|hacks|breach|breaches|"
    r"chip|chips|semiconductor|competition|subsidy|subsidies|minimum wage|"
    r"wage|wages|labor|labour|worker|workers|fortune|entrepreneur|industrialist|"
    r"tycoon|geothermal|grid|power|electricity|renewable|solar|wind|utility|utilities|"
    r"ceo|cfo|company|companies|firm|firms|corporate|employee|employees|"
    r"client|clients|founder|co-founder|revenue|earnings|profit|sales|shareholders?|"
    r"merger|acquisition|workforce|enterprise|retailer|retail|investor|investors|"
    r"investment|funding|startup|startups|bankruptcy|bankruptcies|billionaire|"
    r"donation|pledge|restaurant)\b",
    re.IGNORECASE,
)

# General politics/geopolitics is not automatically business news. These
# explicit headline signals indicate a commercial/economic consequence.
_BUSINESS_IMPACT_SIGNAL = re.compile(
    r"\b(?:business|company|companies|corporate|firm|firms|ceo|cfo|employee|"
    r"employees|jobs|hiring|layoffs|revenue|earnings|profit|sales|shares|stocks?|"
    r"market|markets|investor|investors|investment|funding|startup|startups|"
    r"merger|acquisition|trade|tariff|tariffs|sanction|sanctions|export|exports|"
    r"import|imports|oil|energy|gas|supply|shipping|manufacturing|factory|"
    r"ai|artificial intelligence|cyber|cyberattack|hack|hacks|breach|breaches|"
    r"competition|subsidy|subsidies|minimum wage|wage|wages|labor|labour|worker|workers|"
    r"fortune|entrepreneur|industrialist|tycoon|geothermal|grid|power|electricity|"
    r"renewable|solar|wind|utility|utilities|"
    r"semiconductor|chip|chips|inflation|gdp|economy|economic|bank|banks|rbi|"
    r"interest rate|currency|tax|taxes|budget|capital|credit|debt|bond|bonds|"
    r"finance|financial|retail|retailer|real estate|property|billion|million)\b",
    re.IGNORECASE,
)


def business_relevance_reason(title, classification, evidence_text=""):
    """Return a stable rejection reason, or None when the headline is in scope."""
    headline = str(title or "").strip()
    if not headline:
        return "empty_headline"

    if any(pattern.search(headline) for pattern in _COMPILED_EXCLUSIONS):
        return "non_business_headline"

    # Source/summary evidence may resolve ambiguous business-policy or
    # technology headlines, but never overrides explicit non-business exclusions.
    headline_classification = classify_rss(headline, "")
    category = str(headline_classification.get("category_slug") or "").strip().casefold()
    evidence = str(evidence_text or "").strip()
    if evidence and category in {"uncategorized", "world-international", "india-national", "politics-governance"}:
        context = classify_rss(headline, evidence[:5000])
        context_category = str(context.get("category_slug") or "").strip().casefold()
        corroboration = (
            bool(re.search(r"\b(?:company|companies|firm|firms|ceo|cfo|founder|executive|employee|workers?)\b", evidence, re.I)),
            bool(re.search(r"\b(?:industry|technology|artificial intelligence|ai|energy|geothermal|grid|delivery|manufacturing|semiconductor|chip)\b", evidence, re.I)),
            bool(re.search(r"\b(?:revenue|earnings|profit|sales|subsidy|subsidies|wage|labor|labour|investment|market|economy|economic|trade|tariff)\b", evidence, re.I)),
        )
        if sum(corroboration) >= 2:
            category = context_category if context_category in BUSINESS_CATEGORY_SLUGS else "business-economy"

    # Keep direct corporate stories even if the taxonomy has not yet learned
    # their entity/category keyword.
    if category in {"uncategorized", "lifestyle", "entertainment"} and _UNCATEGORIZED_BUSINESS_SIGNAL.search(headline):
        category = "business-economy"

    if category not in BUSINESS_CATEGORY_SLUGS:
        return "headline_not_business_scope"

    # A country/person headline is not business-relevant merely because it
    # classifies as World or India. Require an explicit commercial/economic
    # consequence in the headline itself.
    if category in {"world-international", "india-national", "politics-governance"}:
        if not _BUSINESS_IMPACT_SIGNAL.search(headline):
            return "no_explicit_business_impact_in_headline"

    return None


def is_business_relevant(title, classification, evidence_text=""):
    return business_relevance_reason(title, classification, evidence_text) is None
