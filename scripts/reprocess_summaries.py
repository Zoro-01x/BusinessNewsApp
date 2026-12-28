"""Regenerate all story summaries with the improved extractive summarizer.
Also re-fetches article text for stories whose content is thin/junk."""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), 'backend'))

from database import get_connection
from summarization import MockSummarizer
from ingestion import extract_article_text

JUNK_MARKERS = ["to play this video", "enable javascript", "share close panel"]


def content_is_junk(content: str) -> bool:
    if not content or len(content) < 800:
        return True
    lower = content.lower()
    return sum(1 for m in JUNK_MARKERS if m in lower) >= 1 and len(content) < 1500


def main():
    summarizer = MockSummarizer()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, headline, content, source_url, summary_60 FROM stories")
    rows = cur.fetchall()

    refetched = 0
    updated = 0
    with open('reprocess_log.txt', 'w', encoding='utf-8') as log:
        for sid, headline, content, url, old_summary in rows:
            # Re-fetch thin/junk content
            if content_is_junk(content):
                new_content = extract_article_text(url)
                if new_content and len(new_content) > len(content or ""):
                    content = new_content
                    cur.execute("UPDATE stories SET content = ? WHERE id = ?", (content[:5000], sid))
                    refetched += 1

            new_summary = summarizer.summarize(headline, content or "", "")
            if new_summary != old_summary:
                cur.execute("UPDATE stories SET summary_60 = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (new_summary, sid))
                updated += 1

            log.write(f"ID {sid}\n")
            log.write(f"  HEADLINE: {headline}\n")
            log.write(f"  OLD: {old_summary}\n")
            log.write(f"  NEW: {new_summary}\n")
            log.write(f"  words: {len(new_summary.split())}\n\n")

        conn.commit()
        log.write(f"\nTOTAL: {len(rows)} stories, {updated} summaries updated, {refetched} articles re-fetched\n")

    conn.close()
    print(f"Done: {len(rows)} stories, {updated} updated, {refetched} refetched")


if __name__ == "__main__":
    main()
