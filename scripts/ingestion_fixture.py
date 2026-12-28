"""Run five fake RSS sources through the real poller using a temporary SQLite DB."""
import json
import logging
import os
import tempfile
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

with tempfile.TemporaryDirectory(prefix="businessnews-fixture-") as tmp:
    os.environ.pop("BUSINESSNEWS_DB", None)
    os.environ["BUSINESSNEWS_DB_PATH"] = str(Path(tmp) / "fixture.sqlite3")
    import feedparser
    import database
    database.DB_PATH = os.environ["BUSINESSNEWS_DB_PATH"]
    database.init_db()
    database.seed_categories_and_industries()
    database.seed_impact_dimensions()
    with database.db_connection() as conn:
        for number in range(5):
            conn.execute(
                "INSERT INTO sources (name, rss_url, enabled) VALUES (?, ?, 1)",
                (f"Fixture Source {number + 1}", f"https://fixture{number + 1}.invalid/rss"),
            )
        conn.commit()

    import poller
    def fake_fetch(url, timeout=8):
        number = url.split("//fixture", 1)[1].split(".", 1)[0]
        xml = f"""<?xml version="1.0"?><rss version="2.0"><channel><title>Fixture {number}</title>
        <item><title>Fixture business funding story {number}</title><link>https://fixture{number}.invalid/story/1</link>
        <description>Startup funding investment growth and technology business news.</description>
        <pubDate>Wed, 24 Dec 2026 04:00:00 GMT</pubDate></item></channel></rss>"""
        return feedparser.parse(xml)
    poller.fetch_rss_feed = fake_fetch
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    metrics = poller.poll_once(run_maintenance=False)
    print("FIXTURE_RESULT " + json.dumps(metrics, sort_keys=True))
    assert metrics["sources"] == 5, metrics
    assert metrics["inserted"] == 5, metrics
    assert metrics["total_ms"] >= 0, metrics
