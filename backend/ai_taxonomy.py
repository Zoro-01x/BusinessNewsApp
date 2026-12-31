"""Batch 3 AI classification taxonomy (combined classify+summarize step).

The summarizer LLM returns, after the 60-word summary, three classification
lines (CATEGORY / SUBCATEGORIES / BUSINESS_IMPACT). This module owns the
closed taxonomy those lines are validated against: the 14 live Turso primary
category slugs, each with exactly five context-aware subcategories.

Validation is strict and fail-safe:
- unknown primary slug -> the whole AI classification is discarded and the
  deterministic keyword classification (rss_taxonomy.classify_rss) stands;
- subcategories that are unknown or belong to a different primary are
  dropped; at most three survive, in first-seen order;
- when no valid subcategory remains, the primary's first subcategory is used
  so every AI-classified story carries 1-3 subcategories.

The keyword taxonomy is NOT removed: it remains the pre-LLM business
relevance gate and the rollback fallback when no LLM classification arrives.
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

# Written to stories.rss_taxonomy_version for AI-classified rows so the
# keyword backfill (COALESCE(rss_taxonomy_version, 0) < TAXONOMY_VERSION=4)
# never overwrites an AI placement with keyword placement.
AI_TAXONOMY_VERSION = 5

MAX_SUBCATEGORIES = 3

# slug -> (display name, short gloss for the LLM prompt, business primary?)
PRIMARY_CATEGORIES: Dict[str, Tuple[str, str, bool]] = {
    "business-economy": ("Business & Economy", "companies, earnings, deals, the wider economy", True),
    "markets-finance": ("Markets & Finance", "stocks, funds, bonds, banking, crypto", True),
    "technology": ("Technology", "software, internet, gadgets, chips, AI products", True),
    "india-national": ("India / National", "Indian domestic affairs", True),
    "world-international": ("World / International", "other countries and global affairs", True),
    "politics-governance": ("Politics & Governance", "elections, government, courts, policy", True),
    "science": ("Science", "research, space and discovery", False),
    "health": ("Health", "medicine, disease and healthcare", False),
    "education-career": ("Education & Career", "exams, universities and careers", False),
    "sports": ("Sports", "sporting events and athletes", False),
    "entertainment": ("Entertainment", "film, TV, music, celebrities, gaming", False),
    "lifestyle": ("Lifestyle", "food, travel, fashion, home and family life", False),
    "environment-weather": ("Environment & Weather", "climate, weather, nature and energy", False),
    "crime-law": ("Crime & Law", "crime, policing, courts and scams", False),
}

BUSINESS_PRIMARY_SLUGS = frozenset(
    slug for slug, (_name, _gloss, business) in PRIMARY_CATEGORIES.items() if business
)

# primary slug -> {subcategory slug -> (display name, gloss)}
SUBCATEGORIES: Dict[str, Dict[str, Tuple[str, str]]] = {
    "business-economy": {
        "corporate-earnings": ("Corporate & Earnings", "company results, deals and strategy"),
        "startups-funding": ("Startups & Funding", "startup funding rounds and venture capital"),
        "trade-policy": ("Trade & Policy", "trade, tariffs, GDP and macro policy"),
        "jobs-labour": ("Jobs & Labour", "hiring, layoffs, wages and labour issues"),
        "real-estate-housing": ("Real Estate & Housing", "property, housing and construction"),
    },
    "markets-finance": {
        "stocks-markets": ("Stocks & Markets", "equities, indices and trading"),
        "mutual-funds-sips": ("Mutual Funds & SIPs", "mutual funds, SIPs and retail investors"),
        "bonds-gsec": ("Bonds & G-Sec", "bond yields and government securities"),
        "banking-rbi": ("Banking & RBI", "banks, RBI policy, rupee and lending"),
        "crypto-assets": ("Crypto Assets", "crypto assets, markets and regulation"),
    },
    "technology": {
        "artificial-intelligence": ("Artificial Intelligence", "AI models, products and research"),
        "gadgets-devices": ("Gadgets & Devices", "phones, wearables and consumer electronics"),
        "cybersecurity": ("Cybersecurity", "hacks, breaches and online safety"),
        "internet-platforms": ("Internet & Platforms", "social media, apps and online platforms"),
        "semiconductors-ev": ("Semiconductors & EVs", "chips and electric vehicles"),
    },
    "india-national": {
        "national-politics": ("National Politics", "Parliament, Union government, national parties"),
        "state-politics": ("State Politics", "state governments and regional affairs"),
        "government-schemes": ("Govt Schemes & Welfare", "public welfare schemes and subsidies"),
        "defence-security": ("Defence & Security", "military, borders and internal security"),
        "agriculture-rural": ("Agriculture & Rural", "farming and the rural economy"),
    },
    "world-international": {
        "united-states": ("United States", "US politics, society and companies"),
        "europe-uk": ("Europe & UK", "European and British affairs"),
        "china-asia": ("China & Asia-Pacific", "China and Asia-Pacific affairs"),
        "middle-east": ("Middle East", "Middle East affairs"),
        "war-diplomacy": ("War & Diplomacy", "conflicts, diplomacy and international relations"),
    },
    "politics-governance": {
        "elections-voting": ("Elections & Voting", "campaigns, results and voters"),
        "courts-judiciary": ("Courts & Judiciary", "judges and landmark rulings"),
        "laws-regulation": ("Laws & Regulation", "new laws, regulators and compliance"),
        "corruption-accountability": ("Corruption & Accountability", "public-office corruption and probes"),
        "public-services": ("Governance & Public Services", "civic services and administration"),
    },
    "science": {
        "space-exploration": ("Space Exploration", "space missions, rockets and astronauts"),
        "scientific-research": ("Research & Discovery", "studies and scientific breakthroughs"),
        "astronomy-physics": ("Astronomy & Physics", "universe, particles and fundamental science"),
        "biology-biotech": ("Biology & Biotech", "life sciences, genetics and biotech"),
        "earth-climate-science": ("Earth & Climate Science", "planet science and climate research"),
    },
    "health": {
        "diseases-outbreaks": ("Diseases & Outbreaks", "illnesses, epidemics and outbreaks"),
        "mental-health-fitness": ("Mental Health & Fitness", "mental health, exercise and wellbeing"),
        "medicine-pharma": ("Medicine & Pharma", "drugs, treatments and pharma companies"),
        "healthcare-system": ("Healthcare System", "hospitals, doctors and health policy"),
        "nutrition-wellness": ("Nutrition & Wellness", "diet and everyday health"),
    },
    "education-career": {
        "exams-admissions": ("Exams & Admissions", "tests, admissions and results"),
        "higher-education": ("Higher Education", "universities, colleges and studying abroad"),
        "careers-skills": ("Careers & Skills", "job skills, placements and career guidance"),
        "edtech-learning": ("EdTech & Learning", "online learning and education startups"),
        "student-life": ("Student Life", "campus life and student issues"),
    },
    "sports": {
        "cricket": ("Cricket", "cricket matches and players"),
        "football": ("Football", "football matches and players"),
        "olympics-multi-sport": ("Olympics & Other Sports", "the Olympics and other sports"),
        "sports-business": ("Sports Business", "sponsorships, leagues and money in sport"),
        "athletes-stories": ("Athletes & Stories", "athlete profiles and human stories"),
    },
    "entertainment": {
        "cinema-ott": ("Cinema & OTT", "films and streaming releases"),
        "music-celebrity": ("Music & Celebrity", "music and celebrities"),
        "gaming-esports": ("Gaming & Esports", "video games and esports"),
        "television-streaming": ("Television & Streaming", "TV shows and streaming television"),
        "box-office-awards": ("Box Office & Awards", "ticket sales and awards shows"),
    },
    "lifestyle": {
        "food-travel": ("Food & Travel", "restaurants, recipes and tourism"),
        "fashion-beauty": ("Fashion & Beauty", "style and the beauty industry"),
        "home-living": ("Home & Living", "homes, interiors and everyday living"),
        "relationships-family": ("Relationships & Family", "family and relationship stories"),
        "pets-animals": ("Pets & Animals", "pets and animal stories"),
    },
    "environment-weather": {
        "weather-disaster": ("Weather & Disasters", "forecasts, floods, storms and heatwaves"),
        "climate-pollution": ("Climate & Pollution", "emissions, air and water pollution"),
        "energy-transition": ("Energy Transition", "renewables and the green energy shift"),
        "wildlife-nature": ("Wildlife & Nature", "animals, forests and conservation"),
        "water-resources": ("Water Resources", "rivers, dams and water scarcity"),
    },
    "crime-law": {
        "crime-incidents": ("Crime Incidents", "violent and property crime reports"),
        "cybercrime-fraud": ("Cybercrime & Fraud", "online scams and digital fraud"),
        "courts-trials": ("Courts & Trials", "court cases and verdicts"),
        "policing-enforcement": ("Policing & Enforcement", "police, arrests and enforcement"),
        "scams-corruption": ("Scams & Corruption", "fraud schemes and corruption cases"),
    },
}

SUBCATEGORY_PARENT: Dict[str, str] = {
    sub_slug: primary_slug
    for primary_slug, subs in SUBCATEGORIES.items()
    for sub_slug in subs
}

ALL_SUBCATEGORY_SLUGS = frozenset(SUBCATEGORY_PARENT)

# Keyword-taxonomy subcategory slug -> Batch 3 subcategory slug. Used only on
# the no-LLM fallback path so legacy stories still gain a sensible subcategory
# under their keyword primary. Imperfect cells (e.g. forex) are acceptable
# there; the AI path does not use this map.
LEGACY_SUBCATEGORY_MAP: Dict[str, str] = {
    "us": "united-states",
    "uk-europe": "europe-uk",
    "china": "china-asia",
    "russia": "war-diplomacy",
    "middle-east": "middle-east",
    "war-conflict": "war-diplomacy",
    "diplomacy": "war-diplomacy",
    "national-politics": "national-politics",
    "states": "state-politics",
    "govt-schemes": "government-schemes",
    "defence": "defence-security",
    "elections": "elections-voting",
    "judiciary-law": "courts-judiciary",
    "corruption-scam": "corruption-accountability",
    "economy-gdp": "trade-policy",
    "rbi-banking": "banking-rbi",
    "startups": "startups-funding",
    "jobs": "jobs-labour",
    "corporate-business": "corporate-earnings",
    "real-estate": "real-estate-housing",
    "agriculture-business": "agriculture-rural",
    "stocks": "stocks-markets",
    "crypto": "crypto-assets",
    "mutual-funds-sip": "mutual-funds-sips",
    "bonds-g-sec": "bonds-gsec",
    "forex": "banking-rbi",
    "commodities": "stocks-markets",
    "ai": "artificial-intelligence",
    "gadgets": "gadgets-devices",
    "cybersecurity": "cybersecurity",
    "spacetech": "space-exploration",
    "ev-chips": "semiconductors-ev",
    "space-research": "space-exploration",
    "diseases": "diseases-outbreaks",
    "mental-health-fitness": "mental-health-fitness",
    "medicine": "medicine-pharma",
    "exams": "exams-admissions",
    "college-abroad": "higher-education",
    "cricket": "cricket",
    "football": "football",
    "olympics-others": "olympics-multi-sport",
    "cinema-ott": "cinema-ott",
    "gaming": "gaming-esports",
    "music-celebrity": "music-celebrity",
    "food-travel": "food-travel",
    "fashion-religion": "fashion-beauty",
    "weather-disaster": "weather-disaster",
    "climate-pollution": "climate-pollution",
    "crime": "crime-incidents",
    "cyber-crime": "cybercrime-fraud",
}


def primary_subcategory_slugs(primary_slug: str) -> Tuple[str, ...]:
    return tuple(SUBCATEGORIES.get(primary_slug or "", {}).keys())


def is_business_primary(primary_slug: str) -> bool:
    return (primary_slug or "") in BUSINESS_PRIMARY_SLUGS


def _normalise_slug(value: object) -> str:
    return str(value or "").strip().casefold()


def validate_classification(
    primary_raw: object,
    subcategories_raw: Iterable[object] | None,
    business_impact_raw: object = "",
) -> Optional[Dict[str, object]]:
    """Validate raw LLM classification lines against the closed taxonomy.

    Returns {"category_slug", "subcategory_slugs" (1-3), "business_impact"}
    or None when the primary slug is not one of the 14 locked categories.
    """
    primary_slug = _normalise_slug(primary_raw)
    if primary_slug not in PRIMARY_CATEGORIES:
        return None

    valid_subs = []
    seen = set()
    allowed = SUBCATEGORIES[primary_slug]
    for raw in subcategories_raw or []:
        slug = _normalise_slug(raw)
        if slug and slug in allowed and slug not in seen:
            seen.add(slug)
            valid_subs.append(slug)
        if len(valid_subs) >= MAX_SUBCATEGORIES:
            break
    if not valid_subs:
        valid_subs = [next(iter(allowed))]

    impact_token = _normalise_slug(business_impact_raw)
    if impact_token in {"yes", "true", "1", "y"}:
        business_impact = True
    elif impact_token in {"no", "false", "0", "n"}:
        business_impact = False
    else:
        business_impact = primary_slug in BUSINESS_PRIMARY_SLUGS

    return {
        "category_slug": primary_slug,
        "subcategory_slugs": valid_subs,
        "business_impact": business_impact,
    }


_CATEGORY_RE = re.compile(r"^\s*CATEGORY\s*:\s*([a-z0-9\-]+)\s*$", re.IGNORECASE | re.MULTILINE)
_SUBCATEGORIES_RE = re.compile(r"^\s*SUBCATEGORIES\s*:\s*([^\n]*)$", re.IGNORECASE | re.MULTILINE)
_BUSINESS_IMPACT_RE = re.compile(r"^\s*BUSINESS_IMPACT\s*:\s*([a-z]+)\s*$", re.IGNORECASE | re.MULTILINE)


def split_classification_output(output: object) -> Tuple[str, Optional[Dict[str, object]]]:
    """Split a combined LLM reply into (summary_text, classification|None).

    The summary is everything before the CATEGORY line; it is returned even
    when the classification lines are missing or invalid so the caller's
    normal summary validation decides accept/reject. Models that ignore the
    classification format entirely keep working (classification is None).
    """
    if not isinstance(output, str):
        return "", None
    match = _CATEGORY_RE.search(output)
    if match is None:
        return output.strip(), None
    summary_text = output[: match.start()].strip()
    primary_raw = match.group(1)
    subs: List[str] = []
    subs_match = _SUBCATEGORIES_RE.search(output, match.start())
    if subs_match is not None:
        subs = [part.strip() for part in re.split(r"[,;]", subs_match.group(1)) if part.strip()]
    impact_raw = ""
    impact_match = _BUSINESS_IMPACT_RE.search(output, match.start())
    if impact_match is not None:
        impact_raw = impact_match.group(1)
    return summary_text, validate_classification(primary_raw, subs, impact_raw)


def fallback_subcategories(primary_slug: str, legacy_subcategory_slug: object) -> List[str]:
    """Derive 0-1 Batch 3 subcategories for the keyword fallback path."""
    primary_slug = _normalise_slug(primary_slug)
    if primary_slug not in PRIMARY_CATEGORIES:
        return []
    mapped = LEGACY_SUBCATEGORY_MAP.get(_normalise_slug(legacy_subcategory_slug))
    if mapped and SUBCATEGORY_PARENT.get(mapped) == primary_slug:
        return [mapped]
    return [next(iter(SUBCATEGORIES[primary_slug]))]


def classification_prompt_block() -> str:
    """Compact taxonomy instructions appended to the summarizer system prompt."""
    category_lines = "\n".join(
        f"- {slug} ({gloss}): {', '.join(SUBCATEGORIES[slug].keys())}"
        for slug, (_name, gloss, _business) in PRIMARY_CATEGORIES.items()
    )
    return (
        "After the summary, add exactly these three lines and nothing else:\n"
        "CATEGORY: <one category slug>\n"
        "SUBCATEGORIES: <1 to 3 subcategory slugs, comma-separated>\n"
        "BUSINESS_IMPACT: yes\n"
        "Choose CATEGORY by the story's main subject from:\n"
        f"{category_lines}\n"
        "SUBCATEGORIES must be chosen only from your CATEGORY's list above.\n"
        "BUSINESS_IMPACT is yes when the story has a clear business, market, industry "
        "or policy consequence — even if its main subject is sport, entertainment, "
        "science or health — otherwise no."
    )
