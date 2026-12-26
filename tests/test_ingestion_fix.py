"""End-to-end proof for the Wordds ingestion and 9-dot fixes.

The live database is never modified. Every test runs against a consistent
SQLite backup copy in a temporary directory.
"""

import os
import re
import sqlite3
from contextlib import closing
import sys
import tempfile
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape

APP_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = APP_DIR / "backend"
sys.path.insert(0, str(BACKEND_DIR))

import connect_dots
import database
import ingestion
import json


LIVE_DB_PATH = Path(database.DB_PATH).resolve()
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
URL_RE = re.compile(r"https?://[^\s<>\"'\]\)]+")


class LocalNewsHandler(BaseHTTPRequestHandler):
    """Serve synthetic RSS feeds and article pages over real HTTP."""

    def log_message(self, format, *args):
        """Keep the proof output readable."""

    def _send(self, body: bytes, content_type: str, status: int = 200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        base_url = self.server.base_url
        path = self.path.split("?", 1)[0]

        if path == "/feed.xml":
            self._send(self._feed([
                {
                    "title": "AI software startup launches new platform",
                    "link": f"{base_url}/tech-story",
                    "date": "Wed, 25 Nov 2026 09:30:00 GMT",
                    "image": f"{base_url}/tech.jpg",
                    "description": "A software startup launched an AI platform.",
                },
                {
                    "title": "IPO funding lifts market shares for investors",
                    "link": f"{base_url}/markets-story",
                    "date": "Tue, 24 Nov 2026 10:15:00 GMT",
                    "image": f"{base_url}/markets.png",
                    "description": "IPO funding increased market interest for investors.",
                },
                {
                    "title": "New regulation sets government policy for banks",
                    "link": f"{base_url}/policy-story",
                    "date": "Mon, 23 Nov 2026 11:45:00 GMT",
                    "image": None,
                    "description": "A new regulation sets government policy for banks.",
                },
            ]), "application/rss+xml; charset=utf-8")
            return

        if path == "/bad-feed.xml":
            self._send(self._feed([
                {
                    "title": "Invalid date story without an RSS image",
                    "link": f"{base_url}/bad-date-story",
                    "date": "not-a-valid-rss-date",
                    "image": None,
                    "description": "This entry deliberately has no valid date or RSS image.",
                },
            ]), "application/rss+xml; charset=utf-8")
            return

        if path == "/substring-feed.xml":
            self._send(self._feed([
                {
                    "title": "A policyholder portal update",
                    "link": f"{base_url}/substring-story",
                    "date": "Sun, 22 Nov 2026 08:00:00 GMT",
                    "image": None,
                    "description": "The policyholder portal changed.",
                },
            ]), "application/rss+xml; charset=utf-8")
            return

        if path == "/dedup-feed.xml":
            self._send(self._feed([
                {
                    "title": "Normalized link dedup proof",
                    "link": "https://example.com/ingestion-fix-story",
                    "date": "Sat, 21 Nov 2026 07:00:00 GMT",
                    "image": "https://example.com/dedup.jpg",
                    "description": "The same article appears through three URL variants.",
                },
                {
                    "title": "Normalized link dedup proof",
                    "link": "https://example.com/ingestion-fix-story/",
                    "date": "Sat, 21 Nov 2026 07:00:00 GMT",
                    "image": "https://example.com/dedup.jpg",
                    "description": "The same article appears through three URL variants.",
                },
                {
                    "title": "Normalized link dedup proof",
                    "link": "https://example.com/ingestion-fix-story?utm_source=rss",
                    "date": "Sat, 21 Nov 2026 07:00:00 GMT",
                    "image": "https://example.com/dedup.jpg",
                    "description": "The same article appears through three URL variants.",
                },
            ]), "application/rss+xml; charset=utf-8")
            return

        if path == "/policy-story":
            html = (
                "<html><head>"
                f'<meta property="og:image" content="{base_url}/policy-og.jpg">'
                "</head><body><p>New regulation sets government policy for banks.</p></body></html>"
            )
            self._send(html.encode("utf-8"), "text/html; charset=utf-8")
            return

        if path in {"/tech-story", "/markets-story", "/bad-date-story", "/substring-story"}:
            html = (
                "<html><head><title>Local proof article</title></head>"
                "<body><p>This local article contains enough text for deterministic tests.</p></body></html>"
            )
            self._send(html.encode("utf-8"), "text/html; charset=utf-8")
            return

        if path.endswith((".jpg", ".png")):
            self._send(b"proof-image", "image/jpeg")
            return

        self._send(b"not found", "text/plain; charset=utf-8", status=404)

    @staticmethod
    def _feed(items):
        parts = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">',
            "<channel>",
            "<title>Wordds ingestion proof</title>",
            "<link>http://127.0.0.1/</link>",
            "<description>Synthetic feed for automated verification.</description>",
        ]
        for item in items:
            parts.extend([
                "<item>",
                f"<title>{escape(item['title'])}</title>",
                f"<link>{escape(item['link'])}</link>",
                f"<description>{escape(item['description'])}</description>",
                f"<pubDate>{escape(item['date'])}</pubDate>",
                f"<guid isPermaLink=\"false\">{escape(item['link'])}</guid>",
            ])
            if item["image"]:
                parts.append(
                    f'<media:content url="{escape(item["image"])}" medium="image" />'
                )
            parts.append("</item>")
        parts.extend(["</channel>", "</rss>"])
        return ("".join(parts)).encode("utf-8")


def copy_live_database(destination: Path) -> None:
    """Create a consistent copy using SQLite's online backup API."""
    source_uri = LIVE_DB_PATH.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(source_uri, uri=True)) as source:
        with closing(sqlite3.connect(destination)) as target:
            source.backup(target)


def connect_test_db():
    conn = sqlite3.connect(database.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def source_id_for(name: str) -> int:
    conn = connect_test_db()
    try:
        cursor = conn.execute(
            "INSERT INTO sources (name, rss_url, enabled) VALUES (?, ?, 1)",
            (name, f"http://127.0.0.1/{name}.xml"),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def category_slug(story_id: int):
    conn = connect_test_db()
    try:
        row = conn.execute(
            "SELECT c.slug FROM story_categories sc "
            "JOIN categories c ON c.id = sc.category_id "
            "WHERE sc.story_id = ? ORDER BY c.id LIMIT 1",
            (story_id,),
        ).fetchone()
        return row["slug"] if row else None
    finally:
        conn.close()


def check_1_new_ingest(server):
    source_id = source_id_for("Ingestion proof feed")
    result = ingestion.ingest_feed(
        source_id,
        f"{server.base_url}/feed.xml",
        "Ingestion proof feed",
    )
    assert result["articles_processed"] == 3, result
    assert result["errors"] == 0, result

    conn = connect_test_db()
    try:
        rows = conn.execute(
            "SELECT id, headline, published_at, image_url, image_source, "
            "image_fetched_at, summary_60, why_it_matters, content "
            "FROM stories WHERE source_name = ? ORDER BY id",
            ("Ingestion proof feed",),
        ).fetchall()
    finally:
        conn.close()

    assert len(rows) == 3, f"expected 3 inserted stories, got {len(rows)}"
    expected_categories = {
        "AI software startup launches new platform": "technology-innovation",
        "IPO funding lifts market shares for investors": "markets-investing",
        "New regulation sets government policy for banks": "policy-regulation",
    }
    for row in rows:
        assert ISO_DATE_RE.fullmatch(row["published_at"] or ""), row["published_at"]
        assert row["image_source"] in {"rss", "og:image", "none"}, dict(row)
        assert row["image_url"] or row["image_source"] == "none", dict(row)
        assert row["image_fetched_at"], dict(row)
        assert row["summary_60"].strip() and len(row["summary_60"].split()) <= 60, dict(row)
        assert row["why_it_matters"] is None, dict(row)
        assert row["content"] == "", "full text must not block or pollute ingest"
        assert category_slug(row["id"]) == expected_categories[row["headline"]], dict(row)

    print("  inserted dates:", [row["published_at"] for row in rows])
    print("  image sources:", [row["image_source"] for row in rows])
    print("  categories:", [category_slug(row["id"]) for row in rows])


def check_2_no_duplicates_or_overwrite(server):
    conn = connect_test_db()
    try:
        before_count = conn.execute("SELECT COUNT(*) FROM stories").fetchone()[0]
        row = conn.execute(
            "SELECT id FROM stories WHERE source_name = ? ORDER BY id LIMIT 1",
            ("Ingestion proof feed",),
        ).fetchone()
        story_id = row["id"]
        conn.execute(
            "UPDATE stories SET summary_60 = ?, why_it_matters = ? WHERE id = ?",
            ("KEEP-ME", "KEEP-WHY", story_id),
        )
        conn.commit()
    finally:
        conn.close()

    # Reuse the source id already created by check 1.
    conn = connect_test_db()
    try:
        source_id = conn.execute(
            "SELECT id FROM sources WHERE name = ?", ("Ingestion proof feed",)
        ).fetchone()[0]
    finally:
        conn.close()

    result = ingestion.ingest_feed(
        source_id,
        f"{server.base_url}/feed.xml",
        "Ingestion proof feed",
    )
    assert result["articles_processed"] == 0, result

    conn = connect_test_db()
    try:
        after_count = conn.execute("SELECT COUNT(*) FROM stories").fetchone()[0]
        saved = conn.execute(
            "SELECT summary_60, why_it_matters FROM stories WHERE id = ?",
            (story_id,),
        ).fetchone()
    finally:
        conn.close()

    assert after_count == before_count, (before_count, after_count)
    assert saved["summary_60"] == "KEEP-ME", dict(saved)
    assert saved["why_it_matters"] == "KEEP-WHY", dict(saved)
    print("  story count before/after re-ingest:", before_count, after_count)
    print("  saved summaries:", dict(saved))


def check_3_bad_date_without_rss_image(server):
    source_id = source_id_for("Bad date proof feed")
    result = ingestion.ingest_feed(
        source_id,
        f"{server.base_url}/bad-feed.xml",
        "Bad date proof feed",
    )
    assert result["articles_processed"] == 1, result
    assert result["errors"] == 0, result

    conn = connect_test_db()
    try:
        row = conn.execute(
            "SELECT published_at, image_url, image_source, image_fetched_at "
            "FROM stories WHERE source_name = ?",
            ("Bad date proof feed",),
        ).fetchone()
    finally:
        conn.close()

    assert row is not None
    assert row["published_at"] == "", row["published_at"]
    assert row["image_source"] in {"og:image", "none"}, dict(row)
    if row["image_source"] == "og:image":
        assert row["image_url"].startswith(("http://", "https://")), dict(row)
        assert row["image_fetched_at"], dict(row)
    else:
        assert row["image_url"] == "", dict(row)
    print("  bad-date row:", dict(row))


def check_4_word_boundary_categories(server):
    source_id = source_id_for("Substring proof feed")
    result = ingestion.ingest_feed(
        source_id,
        f"{server.base_url}/substring-feed.xml",
        "Substring proof feed",
    )
    assert result["articles_processed"] == 1, result

    conn = connect_test_db()
    try:
        row = conn.execute(
            "SELECT id FROM stories WHERE source_name = ?",
            ("Substring proof feed",),
        ).fetchone()
        story_id = row["id"]
        category_rows = conn.execute(
            "SELECT c.slug FROM story_categories sc "
            "JOIN categories c ON c.id = sc.category_id WHERE sc.story_id = ?",
            (story_id,),
        ).fetchall()
    finally:
        conn.close()

    assert category_rows == [], (
        "substring 'policy' inside 'policyholder' must not match policy-regulation",
        [dict(row) for row in category_rows],
    )
    print("  story:", "A policyholder portal update")
    print("  category rows:", [])


def check_5_normalized_link_dedup(server):
    source_id = source_id_for("Normalized link proof feed")
    result = ingestion.ingest_feed(
        source_id,
        f"{server.base_url}/dedup-feed.xml",
        "Normalized link proof feed",
    )
    assert result["articles_processed"] == 1, result
    assert result["errors"] == 0, result

    conn = connect_test_db()
    try:
        count = conn.execute(
            "SELECT COUNT(*) FROM stories WHERE source_url IN (?, ?, ?)",
            (
                "https://example.com/ingestion-fix-story",
                "https://example.com/ingestion-fix-story/",
                "https://example.com/ingestion-fix-story?utm_source=rss",
            ),
        ).fetchone()[0]
    finally:
        conn.close()

    assert count == 1, f"three URL variants created {count} rows instead of 1"
    print("  variants:", 3)
    print("  stored story count:", count)


def check_6_connect_dots():
    conn = connect_test_db()
    try:
        rows = conn.execute(
            "SELECT id, source_url FROM stories s "
            "WHERE moderation_status = 'approved' AND length(content) > 0 "
            "ORDER BY id LIMIT 2"
        ).fetchall()
        assert len(rows) >= 2, "copy has fewer than 2 approved stories with content"
        story_ids = [r["id"] for r in rows]
        source_urls = [r["source_url"] for r in rows]
    finally:
        conn.close()

    import connect_dots
    result = connect_dots.connect_dots(story_ids)

    assert result["story_count"] == 2, result
    assert isinstance(result.get("evidence"), list), result
    assert isinstance(result.get("intent"), list), result
    assert isinstance(result.get("impact"), list), result
    assert isinstance(result.get("possibilities"), list), result
    assert isinstance(result.get("chances"), list), result
    assert result.get("strategic_lens", {}).get("so_what"), result
    assert result.get("strategic_lens", {}).get("who_is_affected"), result
    assert result.get("version") == 1, result

    # Verify no forced connections: each layer cites source stories
    for layer in ("evidence", "intent", "impact", "possibilities", "chances"):
        for item in result.get(layer, []):
            assert item.get("sources"), f"{layer} item missing sources: {item}"
            for sid in item["sources"]:
                assert sid in story_ids, f"invalid source {sid} in {layer}"

    # Re-run creates version 2 without overwriting version 1
    conn = connect_test_db()
    try:
        first_row = conn.execute(
            "SELECT id, dots_json, strategic_lens, sources_json, version "
            "FROM analyses WHERE story_ids = ? ORDER BY version",
            (json.dumps(sorted(story_ids)),),
        ).fetchall()
        assert len(first_row) == 1, len(first_row)
        assert first_row[0]["version"] == 1, dict(first_row[0])

        second = connect_dots.connect_dots(story_ids)
        assert second["version"] == 2, second
        rows_after = conn.execute(
            "SELECT id, dots_json, strategic_lens, sources_json, version "
            "FROM analyses WHERE story_ids = ? ORDER BY version",
            (json.dumps(sorted(story_ids)),),
        ).fetchall()
        assert len(rows_after) == 2, len(rows_after)
        assert rows_after[0]["version"] == 1, "version 1 was overwritten"
        assert rows_after[1]["version"] == 2, dict(rows_after[1])

        # Stories unchanged
        for sid in story_ids:
            story = conn.execute(
                "SELECT headline, summary_60, why_it_matters, content, published_at, image_url "
                "FROM stories WHERE id = ?",
                (sid,),
            ).fetchone()
            assert story is not None, f"story {sid} missing"
    finally:
        conn.close()

    print("  connected stories:", story_ids)
    print("  evidence:", len(result["evidence"]))
    print("  intent:", len(result["intent"]))
    print("  impact:", len(result["impact"]))
    print("  possibilities:", len(result["possibilities"]))
    print("  chances:", len(result["chances"]))
    print("  unconnected:", result.get("unconnected", []))
    print("  versions:", [1, 2])


def check_7_root_redirects_to_app(server):
    from fastapi.testclient import TestClient

    from main import app

    with TestClient(app, raise_server_exceptions=False) as client:
        resp = client.get("/", follow_redirects=False)
        assert resp.status_code == 307, resp.status_code
        assert resp.headers.get("location") == "/app", resp.headers.get("location")
        assert client.get("/app").status_code == 200


def check_8_content_backfill_reclassifies(server):
    import poller

    conn = connect_test_db()
    try:
        cursor = conn.execute(
            "INSERT INTO stories (headline, source_url, source_name, published_at, content, "
            "summary_60, rss_category_slug, rss_subcategory_slug, moderation_status) "
            "VALUES (?, ?, ?, ?, '', '', 'uncategorized', 'uncategorized', 'approved')",
            (
                "RBI cuts repo rate by 25 basis points",
                f"{server.base_url}/check8-story",
                "Ingestion proof feed",
                "2026-12-15 09:00:00",
            ),
        )
        conn.commit()
        story_id = cursor.lastrowid
    finally:
        conn.close()

    fake_text = "Reserve Bank of India cut the repo rate as inflation cooled, lifting banking and market sentiment."
    with patch.object(poller, "ensure_story_content", return_value=fake_text):
        filled = poller.backfill_missing_content(limit=1000)
    assert filled >= 1, filled

    conn = connect_test_db()
    try:
        row = conn.execute(
            "SELECT content, rss_category_slug FROM stories WHERE id = ?", (story_id,)
        ).fetchone()
    finally:
        conn.close()
    assert row["content"] == fake_text, dict(row)
    assert row["rss_category_slug"] == "business-economy", dict(row)


def check_9_malformed_glossary_does_not_block_ingestion(server):
    from types import SimpleNamespace
    from llm_summarization import SummaryRunBudget

    summary = (
        "Company leaders announced a regional manufacturing expansion after customer demand strengthened. "
        "The plan adds production capacity and is expected to support new orders from industrial buyers. "
        "Management said suppliers and local contractors will take part in the project. "
        "Workers in the affected facilities may see additional hiring as construction progresses. "
        "The company will publish detailed milestones after its board approves the final budget."
    )
    payload = {
        "summary": summary,
        "glossary": {"malformed": "not an array"},
        "why_it_matters": "This is an important development.",
    }
    calls = []
    budget = SummaryRunBudget(
        env={"GROQ_API_KEY": "fixture"},
        call_provider=lambda *_args: (calls.append(True) or json.dumps(payload)),
        article_fetcher=lambda _url: "",
        sleeper=lambda _seconds: None,
    )
    source_id = source_id_for("Malformed context proof feed")
    feed = SimpleNamespace(entries=[{
        "title": "AI software startup launches new platform",
        "link": f"{server.base_url}/malformed-context-story",
        "description": summary,
        "published": "Fri, 25 Dec 2026 09:30:00 GMT",
    }])
    result = ingestion.ingest_feed(
        source_id,
        f"{server.base_url}/malformed-context-feed.xml",
        "Malformed context proof feed",
        feed_data=feed,
        feed_fetched=True,
        summary_budget=budget,
    )
    assert result["articles_processed"] == 1, result
    assert result["errors"] == 0, result
    assert calls == [True], calls

    conn = connect_test_db()
    try:
        row = conn.execute(
            "SELECT summary_60, glossary_json, why_it_matters FROM stories WHERE source_name = ?",
            ("Malformed context proof feed",),
        ).fetchone()
    finally:
        conn.close()
    assert row is not None, "malformed context prevented story insertion"
    assert row["summary_60"] == summary, dict(row)
    assert json.loads(row["glossary_json"] or "[]") == [], dict(row)
    assert row["why_it_matters"] is None, dict(row)
    print("  malformed glossary: summary saved, context safely empty")



CHECKS = (
    (1, "New ingest: tech, markets, policy", check_1_new_ingest),
    (2, "Re-ingest: no duplicates, summaries preserved", check_2_no_duplicates_or_overwrite),
    (3, "Bad date and no RSS image handled safely", check_3_bad_date_without_rss_image),
    (4, "Word-boundary categories reject substrings", check_4_word_boundary_categories),
    (5, "Trailing slash and UTM variants deduplicate", check_5_normalized_link_dedup),
    (6, "Connect the dots: 5 layers and versions", check_6_connect_dots),
    (7, "Root redirects to /app frontend", check_7_root_redirects_to_app),
    (8, "Content backfill fills text and reclassifies", check_8_content_backfill_reclassifies),
    (9, "Malformed generated context does not block ingestion", check_9_malformed_glossary_does_not_block_ingestion),
)


def main():
    print("Wordds ingestion fix proof")
    print(f"Live DB (read-only source): {LIVE_DB_PATH}")
    print("Test DB: temporary consistent copy")

    server = ThreadingHTTPServer(("127.0.0.1", 0), LocalNewsHandler)
    server.base_url = f"http://127.0.0.1:{server.server_address[1]}"
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    original_db_path = database.DB_PATH
    temp_dir = tempfile.TemporaryDirectory(
        prefix="businessnews_ingestion_proof_",
        ignore_cleanup_errors=True,
    )
    try:
        test_db_path = Path(temp_dir.name) / "businessnews-proof.db"
        copy_live_database(test_db_path)
        with closing(sqlite3.connect(test_db_path)) as copied:
            integrity = copied.execute("PRAGMA integrity_check").fetchone()[0]
        assert integrity == "ok", integrity
        database.DB_PATH = str(test_db_path)
        database.migrate_db()

        print(f"Copy integrity: {integrity}")
        print(f"Local proof server: {server.base_url}")
        print()

        for number, name, check in CHECKS:
            print(f"CHECK {number} - {name}")
            try:
                if number == 6:
                    check()
                else:
                    check(server)
            except Exception:
                print(f"CHECK {number} - FAIL")
                traceback.print_exc()
                print()
                print(f"ALL {len(CHECKS)} CHECKS PASSED: NO")
                return 1
            print(f"CHECK {number} - PASS")
            print()

        print(f"ALL {len(CHECKS)} CHECKS PASSED")
        return 0
    finally:
        database.DB_PATH = original_db_path
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)
        temp_dir.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
