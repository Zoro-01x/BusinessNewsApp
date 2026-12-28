"""SQLite/Turso connection management, schema initialization, migrations, and seeding."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Iterator
from urllib.parse import urlsplit

DB_PATH = os.environ.get("BUSINESSNEWS_DB_PATH") or str(Path(__file__).resolve().parent.parent / "data" / "businessnews.db")
READ_ONLY = os.environ.get("BUSINESSNEWS_READ_ONLY", "0") == "1"
USE_TURSO = os.environ.get("BUSINESSNEWS_DB", "").strip().lower() == "turso"
DEFAULT_FEEDS_PATH = Path(__file__).resolve().parent.parent / "data" / "rss_feeds.txt"


def _sqlite_regexp(pattern, text):
    """REGEXP implementation so the same queries run on local SQLite and Turso."""
    if text is None:
        return None
    try:
        return 1 if re.search(pattern, text) else 0
    except re.error:
        return None

_KNOWN_SOURCE_NAMES = {
    "feeds.reuters.com": "Reuters",
    "feeds.bloomberg.com": "Bloomberg",
    "www.cnbc.com": "CNBC",
    "economictimes.indiatimes.com": "Economic Times",
    "techcrunch.com": "TechCrunch",
    "venturebeat.com": "VentureBeat",
    "www.wired.com": "Wired",
    "feeds.arstechnica.com": "Ars Technica",
    "www.technologyreview.com": "MIT Technology Review",
    "feeds.bbci.co.uk": "BBC Business",
}


def get_connection():
    """Open a Turso or SQLite connection with the app's standard settings."""
    if USE_TURSO:
        from turso_conn import TursoConnection

        return TursoConnection.from_env()
    if READ_ONLY:
        uri = "file:" + DB_PATH + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=30.0)
    else:
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.create_function("regexp", 2, _sqlite_regexp)
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db_connection() -> Iterator[sqlite3.Connection]:
    """Context manager guaranteeing SQLite connections are always closed."""
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set:
    """Return the column names currently present on a table."""
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {row[1] for row in rows}


def _apply_migrations(conn: sqlite3.Connection) -> None:
    """Apply additive, idempotent schema migrations without changing story rows."""
    columns = _table_columns(conn, "stories")
    additions = (
        ("image_source", "image_source TEXT"),
        ("image_fetched_at", "image_fetched_at TEXT"),
        ("why_it_matters", "why_it_matters TEXT"),
        ("impact_tags", "impact_tags TEXT DEFAULT '[]'"),
        ("rss_category_slug", "rss_category_slug TEXT"),
        ("rss_subcategory_slug", "rss_subcategory_slug TEXT"),
        ("rss_taxonomy_version", "rss_taxonomy_version INTEGER DEFAULT 0"),
        ("pattern", "pattern TEXT"),
        ("hook_headline", "hook_headline TEXT"),
        ("what", "what TEXT"),
        ("why", "why TEXT"),
        ("gains", "gains TEXT"),
        ("loses", "loses TEXT"),
        ("what_next", "what_next TEXT"),
        ("source_sides_present", "source_sides_present INTEGER DEFAULT 0"),
        ("source_text_excerpt", "source_text_excerpt TEXT"),
    )
    for column_name, column_sql in additions:
        if column_name not in columns:
            conn.execute(f"ALTER TABLE stories ADD COLUMN {column_sql}")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS analyses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            story_id INTEGER,
            story_ids TEXT NOT NULL DEFAULT '[]',
            dots_json TEXT NOT NULL,
            strategic_lens TEXT,
            sources_json TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            version INTEGER NOT NULL DEFAULT 1,
            FOREIGN KEY (story_id) REFERENCES stories(id)
        )
        """
    )
    acols = _table_columns(conn, "analyses")
    if "story_ids" not in acols:
        conn.execute("ALTER TABLE analyses ADD COLUMN story_ids TEXT NOT NULL DEFAULT '[]'")

    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_analyses_story_created "
        "ON analyses(story_id, created_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_analyses_story_ids "
        "ON analyses(story_ids, version DESC)"
    )
    if _table_columns(conn, "article_summaries"):
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_article_summaries_story "
            "ON article_summaries(story_id)"
        )

    # ingestion_runs.job_id links per-feed runs to their scheduled job
    # (nullable: legacy rows keep NULL and are never attributed to a job).
    runs_cols = _table_columns(conn, "ingestion_runs")
    if runs_cols and "job_id" not in runs_cols:
        conn.execute("ALTER TABLE ingestion_runs ADD COLUMN job_id INTEGER")
    if runs_cols:
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_ingestion_runs_job_id "
            "ON ingestion_runs(job_id, started_at DESC, id DESC)"
        )

    # Keep candidate-scoped dedup lookups indexed on older databases.
    # init_db calls this migration before story_dedup is created on a fresh DB.
    if _table_columns(conn, "story_dedup"):
        conn.execute("CREATE INDEX IF NOT EXISTS idx_dedup_url_hash ON story_dedup(source_url_hash)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_dedup_title_hash ON story_dedup(title_hash)")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS story_evidence (
            story_id INTEGER PRIMARY KEY,
            source_url TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            text_hash TEXT,
            source_text TEXT,
            evidence_status TEXT NOT NULL CHECK (evidence_status IN ('available', 'insufficient')),
            evidence_reason TEXT,
            char_count INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (story_id) REFERENCES stories(id) ON DELETE CASCADE
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_story_evidence_status ON story_evidence(evidence_status, fetched_at DESC)")

    # Sync story_industries from impact_tags (idempotent)
    rows = conn.execute("SELECT id, impact_tags FROM stories").fetchall()
    for row in rows:
        try:
            tags = json.loads(row[1] or "[]")
        except (ValueError, TypeError):
            tags = []
        for slug in tags:
            ind = conn.execute("SELECT id FROM industries WHERE slug = ?", (slug,)).fetchone()
            if ind:
                conn.execute(
                    "INSERT OR IGNORE INTO story_industries (story_id, industry_id) VALUES (?, ?)",
                    (row[0], ind[0]),
                )


def has_story_pattern_columns(conn) -> bool:
    """Return whether all additive story-pattern columns are present."""
    required = {"pattern","hook_headline","what","why","gains","loses","what_next","source_sides_present"}
    try:
        columns = _table_columns(conn, "stories")
    except (KeyError, IndexError, TypeError, AttributeError):
        # Lightweight test doubles and legacy adapters may not expose PRAGMA rows.
        return False
    return required.issubset(columns)


def ensure_story_pattern_columns() -> None:
    """Apply only the new nullable pattern columns to the active writable database."""
    if READ_ONLY:
        return
    additions = (
        ("pattern", "pattern TEXT"), ("hook_headline", "hook_headline TEXT"),
        ("what", "what TEXT"), ("why", "why TEXT"), ("gains", "gains TEXT"),
        ("loses", "loses TEXT"), ("what_next", "what_next TEXT"),
        ("source_sides_present", "source_sides_present INTEGER DEFAULT 0"),
    )
    with db_connection() as conn:
        columns = _table_columns(conn, "stories")
        for name, declaration in additions:
            if name not in columns:
                conn.execute(f"ALTER TABLE stories ADD COLUMN {declaration}")
        conn.commit()


def migrate_db() -> None:
    """Apply pending additive migrations to the existing database."""
    if READ_ONLY:
        return
    with db_connection() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            _apply_migrations(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise


INGESTION_JOBS_DDL = """
    CREATE TABLE IF NOT EXISTS ingestion_jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at TEXT NOT NULL,
        completed_at TEXT,
        status TEXT NOT NULL,
        articles_found INTEGER DEFAULT 0,
        articles_processed INTEGER DEFAULT 0,
        errors_count INTEGER DEFAULT 0,
        error_details TEXT
    )
"""


def ensure_story_dedup_backfill(conn, batch_size: int = 200) -> int:
    """Backfill legacy dedup keys in bounded, newest-first batches.

    A persistent cursor limits each scheduled pass to at most 200 story rows.
    New stories are indexed as they are inserted, so rows newer than the cursor
    cannot be missed by subsequent batches.
    """
    from ingestion import hash_text, normalized_link_hash

    conn.execute(
        "CREATE TABLE IF NOT EXISTS ingestion_migrations ("
        "name TEXT PRIMARY KEY, last_id INTEGER NOT NULL DEFAULT 0, "
        "complete INTEGER NOT NULL DEFAULT 0)"
    )
    conn.execute(
        "INSERT OR IGNORE INTO ingestion_migrations(name, last_id, complete) "
        "VALUES ('story_dedup_backfill_v1', 0, 0)"
    )
    state = conn.execute(
        "SELECT last_id, complete FROM ingestion_migrations WHERE name = ?",
        ("story_dedup_backfill_v1",),
    ).fetchone()
    if state and int(state[1] or 0):
        return 0

    last_id = int(state[0] or 0) if state else 0
    if last_id == 0:
        maximum = conn.execute("SELECT COALESCE(MAX(id), 0) FROM stories").fetchone()
        last_id = int(maximum[0] or 0) + 1
    rows = conn.execute(
        "SELECT id, source_url, headline FROM stories "
        "WHERE id < ? ORDER BY id DESC LIMIT ?",
        (last_id, max(1, min(200, int(batch_size)))),
    ).fetchall()
    for row in rows:
        source_url = row["source_url"] or ""
        headline = row["headline"] or ""
        if not source_url:
            continue
        conn.execute(
            "INSERT OR IGNORE INTO story_dedup(story_id, source_url_hash, title_hash) "
            "VALUES (?, ?, ?)",
            (row["id"], normalized_link_hash(source_url), hash_text(headline)),
        )
    next_id = min((int(row["id"]) for row in rows), default=last_id)
    complete = 1 if len(rows) < max(1, min(200, int(batch_size))) else 0
    conn.execute(
        "UPDATE ingestion_migrations SET last_id = ?, complete = ? "
        "WHERE name = 'story_dedup_backfill_v1'",
        (next_id, complete),
    )
    return len(rows)


def ensure_ingestion_jobs(conn) -> int:
    """Create job-level ingestion tracking if absent (additive, idempotent).

    One row per scheduled ingestion pass (not per RSS feed, unlike
    ingestion_runs), linked by ingestion_runs.job_id (nullable so legacy
    rows stay valid with NULL). CREATE/ADD-COLUMN only, so it is safe to
    run against the hosted Turso DB where full schema init is avoided.
    """
    conn.execute(INGESTION_JOBS_DDL)
    runs_exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'ingestion_runs'"
    ).fetchone()
    if not runs_exists:
        return 0
    run_cols = {
        row[0]
        for row in conn.execute("SELECT name FROM pragma_table_info('ingestion_runs')").fetchall()
    }
    if "job_id" not in run_cols:
        conn.execute("ALTER TABLE ingestion_runs ADD COLUMN job_id INTEGER")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ingestion_runs_job_id "
        "ON ingestion_runs(job_id, started_at DESC, id DESC)"
    )
    # Additive repair for hosted databases that predate these lookup indexes.
    dedup_exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'story_dedup'"
    ).fetchone()
    if dedup_exists:
        conn.execute("CREATE INDEX IF NOT EXISTS idx_dedup_url_hash ON story_dedup(source_url_hash)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_dedup_title_hash ON story_dedup(title_hash)")
        backfilled_rows = ensure_story_dedup_backfill(conn, batch_size=200)
    else:
        backfilled_rows = 0
    sources_exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sources'"
    ).fetchone()
    if sources_exists:
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_sources_enabled_due "
            "ON sources(enabled, last_fetched_at, id)"
        )
    return backfilled_rows


def init_db() -> None:
    """Initialize the database with all required tables and indexes."""
    with db_connection() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        cursor = conn.cursor()

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                slug TEXT UNIQUE NOT NULL,
                description TEXT,
                is_active BOOLEAN DEFAULT 1,
                sort_order INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        # Note: `industries` stores the 12 business-impact subcategories filtered in the UI.
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS industries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                slug TEXT UNIQUE NOT NULL,
                description TEXT,
                is_active BOOLEAN DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS stories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                headline TEXT NOT NULL,
                summary_60 TEXT,
                source_url TEXT UNIQUE NOT NULL,
                source_name TEXT,
                author TEXT,
                published_at TIMESTAMP,
                category_id INTEGER,
                industry_id INTEGER,
                tags TEXT,
                image_url TEXT,
                content TEXT,
                is_breaking BOOLEAN DEFAULT 0,
                moderation_status TEXT DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (category_id) REFERENCES categories(id),
                FOREIGN KEY (industry_id) REFERENCES industries(id)
            )
            """
        )

        # Older DB files may predate the rss_* columns on stories; apply
        # additive migrations first so the indexes below can be created.
        # (Idempotent: init_db calls _apply_migrations again at the end.)
        _apply_migrations(conn)

        for _idx_sql in (
            "CREATE INDEX IF NOT EXISTS idx_stories_mod_published ON stories(moderation_status, published_at DESC, id DESC)",
            "CREATE INDEX IF NOT EXISTS idx_stories_mod_created ON stories(moderation_status, created_at DESC, id DESC)",
            "CREATE INDEX IF NOT EXISTS idx_stories_rss_category ON stories(rss_category_slug)",
            "CREATE INDEX IF NOT EXISTS idx_stories_rss_subcategory ON stories(rss_subcategory_slug)",
            "CREATE INDEX IF NOT EXISTS idx_stories_source_name ON stories(source_name)",
            "CREATE INDEX IF NOT EXISTS idx_stories_taxonomy_version ON stories(rss_taxonomy_version)",
            "CREATE INDEX IF NOT EXISTS idx_stories_mod_category ON stories(moderation_status, rss_category_slug)",
            "CREATE INDEX IF NOT EXISTS idx_stories_mod_subcategory ON stories(moderation_status, rss_subcategory_slug)",
            "CREATE INDEX IF NOT EXISTS idx_stories_mod_source ON stories(moderation_status, source_name)",
            "CREATE INDEX IF NOT EXISTS idx_stories_sortkey ON stories(moderation_status, (COALESCE(NULLIF(published_at, ''), created_at)) DESC, id DESC)",
        ):
            cursor.execute(_idx_sql)

        cursor.execute(
            """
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
        )

        for _idx_sql in (
            "CREATE INDEX IF NOT EXISTS idx_financial_detected ON financial_events(detected_at DESC, id DESC)",
            "CREATE INDEX IF NOT EXISTS idx_financial_urgency_detected ON financial_events(urgency, detected_at DESC, id DESC)",
        ):
            cursor.execute(_idx_sql)

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS impact_dimensions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                slug TEXT UNIQUE NOT NULL,
                description TEXT,
                sort_order INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS story_impact_tags (
                story_id INTEGER NOT NULL,
                dimension_id INTEGER NOT NULL,
                strength REAL DEFAULT 1.0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (story_id, dimension_id),
                FOREIGN KEY (story_id) REFERENCES stories(id),
                FOREIGN KEY (dimension_id) REFERENCES impact_dimensions(id)
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS story_categories (
                story_id INTEGER NOT NULL,
                category_id INTEGER NOT NULL,
                confidence REAL DEFAULT 1.0,
                assigned_by TEXT DEFAULT 'ai',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (story_id, category_id),
                FOREIGN KEY (story_id) REFERENCES stories(id),
                FOREIGN KEY (category_id) REFERENCES categories(id)
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS story_industries (
                story_id INTEGER NOT NULL,
                industry_id INTEGER NOT NULL,
                confidence REAL DEFAULT 1.0,
                assigned_by TEXT DEFAULT 'ai',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (story_id, industry_id),
                FOREIGN KEY (story_id) REFERENCES stories(id),
                FOREIGN KEY (industry_id) REFERENCES industries(id)
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                website_url TEXT,
                rss_url TEXT UNIQUE NOT NULL,
                source_type TEXT DEFAULT 'rss',
                enabled BOOLEAN DEFAULT 1,
                last_fetched_at TIMESTAMP,
                last_error TEXT,
                reliability_score REAL DEFAULT 1.0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS ingestion_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER,
                job_id INTEGER,
                started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                completed_at TIMESTAMP,
                articles_found INTEGER DEFAULT 0,
                articles_processed INTEGER DEFAULT 0,
                errors_count INTEGER DEFAULT 0,
                error_details TEXT,
                status TEXT DEFAULT 'running',
                FOREIGN KEY (source_id) REFERENCES sources(id)
            )
            """
        )

        cursor.execute(INGESTION_JOBS_DDL)

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS article_summaries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                story_id INTEGER NOT NULL,
                summary TEXT NOT NULL,
                model_name TEXT,
                model_version TEXT,
                prompt_version TEXT,
                generated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                moderation_status TEXT DEFAULT 'pending',
                impact_score REAL DEFAULT 0.0,
                FOREIGN KEY (story_id) REFERENCES stories(id)
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS story_dedup (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                story_id INTEGER NOT NULL,
                source_url_hash TEXT UNIQUE NOT NULL,
                title_hash TEXT UNIQUE NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (story_id) REFERENCES stories(id)
            )
            """
        )

        cursor.execute("CREATE INDEX IF NOT EXISTS idx_stories_category ON stories(category_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_stories_industry ON stories(industry_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_stories_published ON stories(published_at DESC)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_stories_moderation ON stories(moderation_status)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_story_categories_cat ON story_categories(category_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_story_industries_ind ON story_industries(industry_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_dedup_url_hash ON story_dedup(source_url_hash)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_dedup_title_hash ON story_dedup(title_hash)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_sources_enabled_due ON sources(enabled, last_fetched_at, id)")

        _apply_migrations(conn)
        conn.commit()


def seed_categories_and_industries() -> None:
    """Seed the database with initial categories and impact subcategories."""
    categories = [
        ("Markets & Investing", "markets-investing", "Stocks, crypto, commodities, IPOs, funding, M&A"),
        ("Policy & Regulation", "policy-regulation", "Tax, trade, labor, environmental, antitrust"),
        ("Industry & Infrastructure", "industry-infrastructure", "Manufacturing, energy, real estate, logistics"),
        ("Leadership & People", "leadership-people", "Board, CEO, CFO, founders, personal impact on business"),
        ("Technology & Innovation", "technology-innovation", "AI, fintech, SaaS, cybersecurity, automation"),
        ("Global Economy", "global-economy", "FX, central banks, trade, geopolitics"),
        ("Entrepreneurship", "entrepreneurship", "Startups, small business, operations, growth"),
    ]

    industries = [
        ("Borrowing Cost & Credit Access", "borrowing-cost-credit-access", "Interest rates, loans, debt servicing, credit availability"),
        ("Fundraising Window & Valuation Pressure", "fundraising-valuation-pressure", "Raising capital, valuations, investor appetite, funding climate"),
        ("Regulatory Compliance Cost", "regulatory-compliance-cost", "Rules, enforcement, compliance burden, legal exposure"),
        ("Tariff & Cross-Border Cost", "tariff-cross-border-cost", "Taxes, tariffs, trade restrictions, import/export costs"),
        ("Input Cost & Margin Squeeze", "input-cost-margin-squeeze", "Raw materials, energy, input prices, margins"),
        ("Supply Continuity & Lead Time Risk", "supply-continuity-lead-time", "Supply chains, production delays, inventory, logistics"),
        ("Hiring Cost & Talent Availability", "hiring-cost-talent", "Wages, talent pool, recruitment, labor market"),
        ("Customer Spending & Demand Elasticity", "customer-spending-demand", "Consumer demand, spending patterns, market size"),
        ("Competitive Positioning & Pricing Power", "competitive-positioning-pricing", "Competition, market share, pricing ability"),
        ("Build Cost & Tech Obsolescence", "build-cost-tech-obsolescence", "Technology costs, build vs buy, tech becoming outdated"),
        ("Sanctions & Country Exposure", "sanctions-country-exposure", "Country risk, sanctions, geopolitical exposure, trade relations"),
        ("Currency Mismatch & Repayment Risk", "currency-mismatch-repayment", "Exchange rates, currency exposure, debt repayment"),
    ]

    with db_connection() as conn:
        cursor = conn.cursor()
        for idx, (name, slug, desc) in enumerate(categories):
            cursor.execute(
                "INSERT OR IGNORE INTO categories (name, slug, description, sort_order) VALUES (?, ?, ?, ?)",
                (name, slug, desc, idx + 1),
            )
        for name, slug, desc in industries:
            cursor.execute(
                "INSERT OR IGNORE INTO industries (name, slug, description) VALUES (?, ?, ?)",
                (name, slug, desc),
            )
        conn.commit()


def seed_impact_dimensions() -> None:
    """Seed the 10 business-impact dimensions."""
    dims = [
        ("Investment & Capital Allocation", "investment-capital-allocation", "Where money goes, risk appetite, valuations, fundraising climate", 1),
        ("Economic Conditions", "economic-conditions", "Growth, inflation, spending power, aggregate demand", 2),
        ("Policy & Regulatory Environment", "policy-regulatory-environment", "Rules, enforcement, compliance expectations, legal risk", 3),
        ("Market Sentiment & Psychology", "market-sentiment-psychology", "Confidence, fear, hype, expectations of founders, investors, consumers", 4),
        ("Business Operations & Costs", "business-operations-costs", "Cost to run, supply, logistics, hiring, day-to-day execution", 5),
        ("Technology & Innovation Landscape", "technology-innovation-landscape", "What can be built, how fast, by whom, at what cost", 6),
        ("Geopolitics & Trade Relations", "geopolitics-trade-relations", "Country relations, trade flows, sanctions risk, cross-border business", 7),
        ("Competitive Dynamics", "competitive-dynamics", "Who wins / loses, who gains advantage, market structure", 8),
        ("Consumer Behaviour & Demand", "consumer-behaviour-demand", "What consumers buy, spend, expect, can access", 9),
        ("Financial Markets & Currency", "financial-markets-currency", "Stock prices, bond yields, currency value, volatility", 10),
    ]
    with db_connection() as conn:
        cursor = conn.cursor()
        for name, slug, desc, order in dims:
            cursor.execute(
                "INSERT OR IGNORE INTO impact_dimensions (name, slug, description, sort_order) VALUES (?, ?, ?, ?)",
                (name, slug, desc, order),
            )
        conn.commit()


def _source_name_from_url(rss_url: str) -> str:
    parsed = urlsplit(rss_url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    if host == "feeds.bbci.co.uk":
        if "entertainment" in path: return "BBC Entertainment"
        if "health" in path: return "BBC Health"
        if "sport" in path: return "BBC Sport"
        if "science" in path or "environment" in path: return "BBC Science & Environment"
        if "world" in path: return "BBC World"
        return "BBC Business"
    if host == "www.theguardian.com" and "lifeandstyle" in path: return "The Guardian Lifestyle"
    if host == "variety.com": return "Variety"
    if host == "deadline.com": return "Deadline"
    if host == "www.hollywoodreporter.com": return "The Hollywood Reporter"
    if host in _KNOWN_SOURCE_NAMES:
        return _KNOWN_SOURCE_NAMES[host]
    clean = host.removeprefix("www.").removeprefix("feeds.")
    return clean.split(".")[0].capitalize() if clean else "RSS Feed"


def seed_sources_from_file(feeds_path: Path = DEFAULT_FEEDS_PATH) -> int:
    """Idempotently add any RSS sources newly listed in rss_feeds.txt."""
    if not feeds_path.exists():
        return 0
    with db_connection() as conn:
        before = int(conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0])
        for raw_line in feeds_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            parsed = urlsplit(line)
            website = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
            conn.execute(
                "INSERT OR IGNORE INTO sources (name, website_url, rss_url, enabled) VALUES (?, ?, ?, 1)",
                (_source_name_from_url(line), website, line),
            )
        after = int(conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0])
        conn.commit()
        return max(0, after - before)


def backfill_rss_taxonomy(conn) -> None:
    """Classify stories missing an RSS taxonomy tag (idempotent).

    Uses Sam's keyword map (rss_taxonomy.classify_rss) over headline +
    summary_60/content so pre-existing stories land in the same taxonomy
    that ingestion now assigns to new stories.
    """
    from rss_taxonomy import TAXONOMY_VERSION, classify_rss

    # Reclassify rows stamped with an older taxonomy version (or never
    # stamped). Each processed row is stamped with TAXONOMY_VERSION, so
    # this only does work after a scoring/keyword revision.
    rows = conn.execute(
        "SELECT id, headline, summary_60, content FROM stories "
        "WHERE COALESCE(rss_taxonomy_version, 0) < ?",
        (TAXONOMY_VERSION,),
    ).fetchall()
    for row in rows:
        try:
            result = classify_rss(
                row["headline"] or "",
                row["summary_60"] or row["content"] or "",
            )
            conn.execute(
                "UPDATE stories SET rss_category_slug = ?, rss_subcategory_slug = ?, "
                "rss_taxonomy_version = ? WHERE id = ?",
                (result["category_slug"], result["subcategory_slug"], TAXONOMY_VERSION, row["id"]),
            )
        except Exception:
            continue


def init_app_db() -> None:
    """Initialize schema and ensure reference data is seeded. No-op on read-only filesystems."""
    if READ_ONLY:
        return
    init_db()
    seed_categories_and_industries()
    seed_impact_dimensions()
    seed_sources_from_file()
    with db_connection() as conn:
        try:
            backfill_rss_taxonomy(conn)
            conn.commit()
        except Exception:
            conn.rollback()


if __name__ == "__main__":
    init_app_db()
    print("Database initialized and seeded successfully.")


def save_story_evidence(conn, story_id: int, source_url: str, source_text: str, fetched_at: str, reason: str = "", minimum_chars: int = 600) -> dict:
    """Persist one bounded source snapshot; short/empty fetches are explicitly insufficient."""
    import hashlib

    text = " ".join(str(source_text or "").split())
    status = "available" if len(text) >= minimum_chars and not reason else "insufficient"
    evidence_reason = None if status == "available" else (reason or "short_text")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest() if text else None
    conn.execute(
        """INSERT INTO story_evidence
           (story_id, source_url, fetched_at, text_hash, source_text, evidence_status, evidence_reason, char_count)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(story_id) DO UPDATE SET
             source_url=excluded.source_url, fetched_at=excluded.fetched_at,
             text_hash=excluded.text_hash, source_text=excluded.source_text,
             evidence_status=excluded.evidence_status, evidence_reason=excluded.evidence_reason,
             char_count=excluded.char_count""",
        (int(story_id), str(source_url or ""), fetched_at, digest, text or None, status, evidence_reason, len(text)),
    )
    return {"story_id": int(story_id), "char_count": len(text), "text_hash": digest,
            "evidence_status": status, "evidence_reason": evidence_reason}


def get_story_evidence(conn, story_id: int):
    """Retrieve a stored source snapshot without silently accepting a hash mismatch."""
    row = conn.execute(
        "SELECT story_id, source_url, fetched_at, text_hash, source_text, evidence_status, evidence_reason, char_count FROM story_evidence WHERE story_id = ?",
        (int(story_id),),
    ).fetchone()
    if row is None:
        return None
    result = dict(row)
    text = result.get("source_text") or ""
    actual = hashlib.sha256(text.encode("utf-8")).hexdigest() if text else None
    if actual != result.get("text_hash"):
        result["evidence_status"] = "insufficient"
        result["evidence_reason"] = "text_hash_mismatch"
    return result
