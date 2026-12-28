import hashlib
import sqlite3
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from database import _apply_migrations, get_story_evidence, save_story_evidence


class StoryEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("""CREATE TABLE stories (
            id INTEGER PRIMARY KEY, headline TEXT NOT NULL, source_url TEXT UNIQUE NOT NULL,
            impact_tags TEXT DEFAULT '[]'
        )""")
        self.conn.execute('CREATE TABLE industries (id INTEGER PRIMARY KEY, slug TEXT)')
        self.conn.execute('CREATE TABLE story_industries (story_id INTEGER, industry_id INTEGER, UNIQUE(story_id, industry_id))')
        _apply_migrations(self.conn)
        self.conn.execute("INSERT INTO stories(id, headline, source_url) VALUES (1, 'Test', 'https://example.com/a')")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_save_retrieve_and_hash(self):
        text = "A" * 700
        saved = save_story_evidence(self.conn, 1, "https://example.com/a", text, "2026-12-28T10:00:00Z")
        self.conn.commit()
        loaded = get_story_evidence(self.conn, 1)
        self.assertEqual(saved["evidence_status"], "available")
        self.assertEqual(loaded["source_text"], text)
        self.assertEqual(loaded["text_hash"], hashlib.sha256(text.encode()).hexdigest())

    def test_hash_mismatch_is_insufficient(self):
        save_story_evidence(self.conn, 1, "https://example.com/a", "B" * 700, "2026-12-28T10:00:00Z")
        self.conn.execute("UPDATE story_evidence SET source_text = ? WHERE story_id = 1", ("tampered",))
        self.conn.commit()
        loaded = get_story_evidence(self.conn, 1)
        self.assertEqual(loaded["evidence_status"], "insufficient")
        self.assertEqual(loaded["evidence_reason"], "text_hash_mismatch")

    def test_short_text_is_insufficient(self):
        saved = save_story_evidence(self.conn, 1, "https://example.com/a", "short", "2026-12-28T10:00:00Z")
        self.assertEqual(saved["evidence_status"], "insufficient")
        self.assertEqual(saved["evidence_reason"], "short_text")

    def test_fetch_failure_is_insufficient(self):
        saved = save_story_evidence(self.conn, 1, "https://example.com/a", "", "2026-12-28T10:00:00Z", reason="fetch_failed")
        self.assertEqual(saved["evidence_status"], "insufficient")
        self.assertEqual(saved["evidence_reason"], "fetch_failed")


if __name__ == "__main__":
    unittest.main()
