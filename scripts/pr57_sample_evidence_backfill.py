"""Read-only 17-story evidence backfill into an ephemeral SQLite database."""
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from database import save_story_evidence
from llm_summarization import fetch_article_text

API = os.environ.get("WORDDS_READONLY_API", "https://business-news-app.vercel.app").rstrip("/")
IDS = [24195, 24189, 24149, 24150, 24174, 24083, 23970, 23975, 23966,
       23932, 23919, 23905, 23888, 23891, 23894, 23873, 23836]
OUT = ROOT / "artifacts" / "pr57-evidence-backfill"
OUT.mkdir(parents=True, exist_ok=True)


def get_story(story_id):
    # Public GET only. No admin token, POST, or production database connection.
    url = f"{API}/stories/{story_id}"
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Wordds-evidence-audit/1.0"})
    with urllib.request.urlopen(req, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if isinstance(payload, list):
        payload = next((x for x in payload if int(x.get("id", -1)) == story_id), None)
    if not isinstance(payload, dict) or int(payload.get("id", -1)) != story_id:
        raise LookupError("story_not_found_in_readonly_api")
    url = payload.get("source_url")
    if not url:
        raise LookupError("source_url_missing")
    return str(url)


def main():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE stories (id INTEGER PRIMARY KEY)")
    conn.execute("""CREATE TABLE story_evidence (
        story_id INTEGER PRIMARY KEY, source_url TEXT NOT NULL, fetched_at TEXT NOT NULL,
        text_hash TEXT, source_text TEXT, evidence_status TEXT NOT NULL,
        evidence_reason TEXT, char_count INTEGER NOT NULL DEFAULT 0)""")
    results = []
    for story_id in IDS:
        source_url, body, reason = "", "", ""
        try:
            source_url = get_story(story_id)
        except urllib.error.HTTPError as exc:
            reason = f"api_http_{exc.code}"
        except urllib.error.URLError:
            reason = "api_unreachable"
        except Exception as exc:
            reason = str(exc) or type(exc).__name__
        if source_url:
            try:
                body = fetch_article_text(source_url) or ""
                if not body:
                    reason = "fetch_failed_or_paywalled"
                elif len(" ".join(body.split())) < 600:
                    reason = "short_text"
            except Exception:
                reason = "fetch_failed"
        saved = save_story_evidence(
            conn, story_id, source_url, body,
            datetime.now(timezone.utc).isoformat(), reason=reason,
        )
        results.append(saved)
        print(f'{story_id}\t{saved["char_count"]}\t{saved["text_hash"] or ""}\t{saved["evidence_status"]}\t{saved["evidence_reason"] or ""}', flush=True)
    report = OUT / "sample-evidence-backfill.tsv"
    report.write_text("story_id\tchars\thash\tstatus\treason\n" + "".join(
        f'{r["story_id"]}\t{r["char_count"]}\t{r["text_hash"] or ""}\t{r["evidence_status"]}\t{r["evidence_reason"] or ""}\n'
        for r in results), encoding="utf-8")
    (OUT / "sample-evidence-backfill.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    if len(results) != 17:
        raise SystemExit(f"Expected 17 rows; got {len(results)}")


if __name__ == "__main__":
    main()
