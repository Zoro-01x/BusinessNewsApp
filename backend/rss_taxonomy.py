"""RSS keyword taxonomy for auto-ingest classification (Sam's map, 11 Dec 2026).

Rule (Sam's spec): check Title + Description in lowercase. Score of a
subcategory = number of its distinct include keywords matched (word
boundaries, optional plural suffix). Highest score wins; ties break by the
Priority column (lower wins), then by map order. Score 0 everywhere ->
Uncategorized (never guess).

Revision 2 (12 Dec audit): a keyword matched in the TITLE scores 3,
in the description only 1 - incidental body mentions were overriding the
actual headline topic on ~37% of stories. India boost is +3 (one headline
hit). Polysemous keywords "border"/"loc" (India Defence) and "flat"
(Real Estate) were removed: audit showed finance stories winning India/
Defence via incidental summary mentions, amplified by the +2 boost.

Revision 3 (12 Dec, Sam: "categorization must not be like that"): a lone
description mention must not categorize a story - the winning score must
reach 3 (one headline hit, or three description hits), otherwise the story
is Uncategorized rather than misfiled on an incidental word (e.g. "theft"
inside "Grand Theft Auto" in a gaming article's summary). Adds the Gaming
subcategory under Entertainment and excludes "grand theft auto" from Crime.

Exclude handling: an exclude phrase that matches suppresses include keywords
that are substrings of it in that subcategory (e.g. "war" inside the exclude
phrase "war movie" no longer counts for War & Conflict). No blanket penalty:
a legitimate keyword hit elsewhere in the article still counts, and the
priority tie-break resolves the rest (e.g. "gold price" + "jewellery
fashion" -> Markets & Finance/Commodities at priority 1 beats Lifestyle).

India-first boost: if the word "india" appears, the best-scoring India /
National subcategory (only when it already scored > 0) gains +2.
"""

import re
from typing import Dict, List, Tuple

# (category, subcategory, include keywords, [(exclude phrase, target)], priority)
TAXONOMY: List[Tuple[str, str, List[str], List[Tuple[str, str]], int]] = [
    ("World / International", "US", ["usa", "united states", "white house", "pentagon", "trump", "biden", "congress", "senate", "washington"], [("usd", "Finance"), ("us dollar", "Finance")], 1),
    ("World / International", "UK / Europe", ["uk", "britain", "london", "france", "germany", "eu", "european union", "nato", "brussels", "paris", "berlin"], [], 1),
    ("World / International", "China", ["china", "beijing", "xi jinping", "taiwan", "hong kong", "people's liberation army"], [("china clay", ""), ("made in china product review", "")], 1),
    ("World / International", "Russia", ["russia", "moscow", "putin", "kremlin", "russian army", "wagner"], [("russian salad", "Lifestyle")], 1),
    ("World / International", "Middle East", ["iran", "israel", "saudi", "uae", "qatar", "yemen", "houthi", "gaza", "palestine", "hormuz", "tel aviv", "tehran", "riyadh", "dubai"], [], 1),
    ("World / International", "War & Conflict", ["war", "missile strike", "airstrike", "invasion", "ceasefire", "peace talks", "troops", "drone attack", "blockade", "martial law"], [("war movie", "Entertainment"), ("war game", "Sports")], 2),
    ("World / International", "Diplomacy", ["summit", "g7", "g20", "brics", "un", "united nations", "bilateral", "foreign minister", "envoy", "treaty", "sanctions"], [], 2),
    ("India / National", "National Politics", ["modi", "parliament", "lok sabha", "rajya sabha", "bjp", "congress", "aap", "election commission", "cm", "chief minister"], [], 1),
    ("India / National", "States", ["gujarat", "maharashtra", "delhi", "uttar pradesh", "kerala", "karnataka", "tamil nadu", "rajasthan", "surat", "ahmedabad", "mumbai"], [], 1),
    ("India / National", "Govt Schemes", ["pm awas", "jan dhan", "ayushman", "mnrega", "pm kisan", "subsidy", "ration card", "aadhaar", "upi"], [], 2),
    ("India / National", "Defence", ["indian army", "navy", "air force", "drdo", "rafale", "tejas", "agni missile", "army", "bsf", "crpf", "jawan", "soldier", "personnel"], [], 1),
    ("Politics & Governance", "Elections", ["election", "voting", "polling", "exit poll", "voter", "constituency", "campaign", "manifesto"], [("election of board", "Business")], 2),
    ("Politics & Governance", "Judiciary / Law", ["supreme court", "high court", "verdict", "judgement", "pil", "bail", "arrest warrant", "cbi", "ed", "income tax raid", "defamation", "complaint", "protest", "questioned", "summons", "bail plea", "chargesheet"], [], 1),
    ("Politics & Governance", "Corruption / Scam", ["scam", "corruption", "bribe", "fraud case", "ed raid", "money laundering"], [("crypto scam", "Finance")], 2),
    ("Business & Economy", "Economy / GDP", ["gdp", "economy", "recession", "inflation", "cpi", "wpi", "fiscal deficit", "current account deficit", "cad", "trade deficit"], [], 1),
    ("Business & Economy", "RBI / Banking", ["rbi", "repo rate", "mpc", "reserve bank", "interest rate", "bank", "npa", "sbi", "hdfc bank", "icici", "loan", "emi", "fd rate"], [], 1),
    ("Business & Economy", "Startups", ["startup", "unicorn", "funding", "series a", "series b", "venture capital", "angel investor", "ipo-bound startup"], [], 2),
    ("Business & Economy", "Jobs", ["jobs", "unemployment", "hiring", "layoff", "layoffs", "retrenchment", "payroll", "epfo", "jobless"], [("job vacancy ad", "Education")], 2),
    ("Business & Economy", "Real Estate", ["real estate", "property prices", "housing", "builder", "rera", "rent", "commercial property", "office", "coworking", "flex office", "workplace", "land", "plot", "flat price"], [], 2),
    ("Business & Economy", "Agriculture Business", ["msp", "crop", "farmer", "mandi", "wheat", "rice", "sugar", "cotton", "onion price", "monsoon crop"], [("recipe with wheat", "Lifestyle")], 2),
    ("Markets & Finance", "Stocks", ["sensex", "nifty", "stock market", "share price", "bse", "nse", "fii", "dii", "bull market", "bear market", "market crash", "dow", "dow jones", "nasdaq", "wall street", "equity", "billionaire", "wealth", "net worth", "epf", "epfo", "pension corpus", "dividend", "brokerage"], [], 1),
    ("Markets & Finance", "Crypto", ["bitcoin", "crypto", "ethereum", "btc", "dogecoin", "binance", "blockchain coin price", "web3 token"], [("blockchain technology", "Technology")], 1),
    ("Markets & Finance", "Mutual Funds / SIP", ["mutual fund", "sip", "nav", "etf", "index fund", "nfo", "amc", "portfolio"], [], 1),
    ("Markets & Finance", "Bonds / G-Sec", ["bond yield", "g-sec", "treasury bill", "t-bill", "government bond", "10-year yield", "omo", "debt auction"], [("james bond", "Entertainment")], 1),
    ("Markets & Finance", "Forex", ["rupee", "dollar", "usd/inr", "forex", "currency", "dollar index", "euro", "pound", "yen", "exchange rate"], [], 1),
    ("Markets & Finance", "Commodities", ["gold price", "silver price", "brent crude", "wti", "crude oil", "opec", "natural gas", "copper price", "gold import"], [("gold jewellery fashion", "Lifestyle")], 1),
    ("Technology", "AI", ["ai", "artificial intelligence", "chatgpt", "gemini", "grok", "openai", "llm", "machine learning", "deepseek", "copilot"], [], 1),
    ("Technology", "Gadgets", ["iphone", "samsung", "smartphone", "launch", "android", "laptop", "phone price", "gadget review"], [], 2),
    ("Technology", "Cybersecurity", ["hack", "hacked", "data breach", "ransomware", "phishing", "cyber attack", "malware", "data leak"], [], 1),
    ("Technology", "SpaceTech", ["isro", "nasa", "spacex", "rocket launch", "satellite", "chandrayaan", "gaganyaan", "asteroid"], [("space movie", "Entertainment")], 1),
    ("Technology", "EV / Chips", ["ev", "electric vehicle", "tesla", "byd", "semiconductor", "chip", "nvidia", "tsmc", "battery"], [], 1),
    ("Science", "Space / Research", ["black hole", "nasa study", "research finds", "scientists discover", "fossil", "dinosaur", "quantum", "experiment"], [], 2),
    ("Health", "Diseases", ["covid", "dengue", "malaria", "cancer", "diabetes", "heart attack", "virus", "outbreak", "infection", "fever"], [], 1),
    ("Health", "Mental Health / Fitness", ["mental health", "depression", "anxiety", "workout", "gym", "yoga", "diet", "weight loss", "protein", "sleep"], [], 2),
    ("Health", "Medicine", ["vaccine", "medicine", "drug", "fda approval", "clinical trial", "hospital", "doctor", "surgery"], [("drug smuggling", "Crime")], 1),
    ("Education & Career", "Exams", ["upsc", "jee", "neet", "ssc", "board exam", "cbse", "result declared", "admit card", "cut off", "answer key"], [], 1),
    ("Education & Career", "College / Abroad", ["university", "college admission", "study abroad", "iit", "iim", "scholarship", "visa student"], [], 2),
    ("Sports", "Cricket", ["cricket", "ipl", "t20", "test match", "odi", "kohli", "rohit", "bcci", "world cup cricket", "wicket", "captain", "captaincy", "kkr", "csk", "rcb", "srh", "pbks", "lsq", "kxip", "lsg", "stokes", "bumrah", "psl", "ranji", "duli", "auction", "retention", "purse", "lsq", "pbks", "kxip", "rcb", "srh", "lsg"], [], 1),
    ("Sports", "Football", ["football", "fifa", "premier league", "la liga", "messi", "ronaldo", "isl", "champions league"], [], 1),
    ("Sports", "Olympics / Others", ["olympics", "tennis", "wimbledon", "hockey", "kabaddi", "f1", "formula 1", "esports", "badminton"], [], 2),
    ("Entertainment", "Cinema / OTT", ["bollywood", "hollywood", "movie release", "box office", "netflix", "ott", "web series", "trailer", "actor", "actress"], [], 1),
    ("Entertainment", "Gaming", ["video game", "gaming", "gta", "grand theft auto", "game", "xbox", "playstation", "nintendo", "game awards"], [], 1),
    ("Entertainment", "Music / Celebrity", ["song", "album", "concert", "singer", "celebrity", "bigg boss", "award show", "filmfare"], [], 2),
    ("Lifestyle", "Food / Travel", ["recipe", "food", "restaurant", "travel", "tourism", "flight", "hotel", "visa tourist", "destination"], [("food inflation", "Business")], 2),
    ("Lifestyle", "Fashion / Religion", ["fashion", "horoscope", "astrology", "zodiac", "religion", "temple", "festival", "diwali", "eid", "wedding"], [], 2),
    ("Environment & Weather", "Weather / Disaster", ["weather", "monsoon", "rain", "cyclone", "flood", "earthquake", "landslide", "heatwave", "cold wave", "imd alert"], [], 1),
    ("Environment & Weather", "Climate / Pollution", ["climate change", "aqi", "pollution", "smog", "delhi air", "plastic ban", "solar", "green energy", "ev policy"], [], 1),
    ("Crime & Law", "Crime", ["murder", "robbery", "theft", "rape", "kidnapping", "police arrest", "encounter", "firing", "accident", "road accident"], [("accident movie", "Entertainment"), ("grand theft auto", "Entertainment")], 1),
    ("Crime & Law", "Cyber Crime", ["online fraud", "upi fraud", "scam call", "phishing scam", "fake website", "otp fraud"], [], 1),
]

UNCATEGORIZED = "Uncategorized"

# Bump whenever scoring/keywords change so stored classifications refresh.
TAXONOMY_VERSION = 4


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")


def _matches(text_lower: str, keyword: str) -> bool:
    kw = keyword.lower()
    return re.search(r"\b" + re.escape(kw) + r"(?:s|es)?\b", text_lower) is not None


CATEGORY_NAMES: Dict[str, str] = {}
SUBCATEGORY_NAMES: Dict[str, str] = {}
for _cat, _sub, _kws, _excs, _pri in TAXONOMY:
    CATEGORY_NAMES[slugify(_cat)] = _cat
    SUBCATEGORY_NAMES[slugify(_sub)] = _sub
CATEGORY_NAMES[slugify(UNCATEGORIZED)] = UNCATEGORIZED
SUBCATEGORY_NAMES[slugify(UNCATEGORIZED)] = UNCATEGORIZED


def classify_rss(title: str, description: str = "") -> Dict[str, object]:
    """Classify one article (Title + Description) per Sam's rules.

    Returns dict with category/subcategory names + slugs and winning score.
    Score 0 everywhere -> Uncategorized (never guess).
    """
    title_text = (title or "").lower()
    desc_text = (description or "").lower()
    text = f"{title_text} {desc_text}"
    scores: List[int] = []
    for _cat, _sub, keywords, excludes, _pri in TAXONOMY:
        exclude_phrases = [phrase for phrase, _target in excludes if _matches(text, phrase)]
        score = 0
        for kw in keywords:
            in_title = _matches(title_text, kw)
            in_desc = _matches(desc_text, kw)
            if not (in_title or in_desc):
                continue
            if any(kw.lower() in phrase.lower() for phrase in exclude_phrases):
                continue
            # Headline hits outweigh incidental description mentions 3:1.
            score += 3 if in_title else 1
        scores.append(score)

    # India-first boost: +3 to the best already-scoring India/National entry.
    if _matches(text, "india"):
        india_best = None
        for idx, (cat, _sub, _kws, _excs, pri) in enumerate(TAXONOMY):
            if cat != "India / National" or scores[idx] <= 0:
                continue
            key = (-scores[idx], pri, idx)
            if india_best is None or key < india_best[0]:
                india_best = (key, idx)
        if india_best is not None:
            scores[india_best[1]] += 3

    best_idx = None
    best_key = None
    for idx, (_cat, _sub, _kws, _excs, pri) in enumerate(TAXONOMY):
        if scores[idx] <= 0:
            continue
        key = (-scores[idx], pri, idx)
        if best_key is None or key < best_key:
            best_key = key
            best_idx = idx

    # Revision 3: a lone incidental mention (score 1-2) must not file the
    # story - Uncategorized is honest, a wrong category is not.
    if best_idx is None or scores[best_idx] < 3:
        return {
            "category": UNCATEGORIZED,
            "subcategory": UNCATEGORIZED,
            "category_slug": slugify(UNCATEGORIZED),
            "subcategory_slug": slugify(UNCATEGORIZED),
            "score": scores[best_idx] if best_idx is not None else 0,
        }
    cat, sub, _kws, _excs, _pri = TAXONOMY[best_idx]
    return {
        "category": cat,
        "subcategory": sub,
        "category_slug": slugify(cat),
        "subcategory_slug": slugify(sub),
        "score": scores[best_idx],
    }
