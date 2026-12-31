"""Recent-48h health guardrail in scripts/phase3_gate_audit.py."""
import importlib.util
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _load_audit():
    spec = importlib.util.spec_from_file_location(
        "phase3_gate_audit",
        Path(__file__).resolve().parent.parent.parent / "scripts" / "phase3_gate_audit.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


audit = _load_audit()

VALID = (
    "The company reported stronger quarterly revenue on Tuesday as demand improved "
    "across regions and disciplined cost control helped protect margins during the "
    "period while analysts noted hiring plans remain cautious as firms await clearer "
    "signals on interest rates in the coming financial year ahead today."
)


def make_conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE stories (id INTEGER PRIMARY KEY, headline TEXT, summary_60 TEXT, "
        "image_url TEXT, moderation_status TEXT, created_at TEXT)"
    )
    conn.execute(
        "CREATE TABLE story_index_notes (story_id INTEGER PRIMARY KEY, status TEXT)"
    )
    conn.execute(
        "CREATE TABLE story_connections (id INTEGER PRIMARY KEY, from_story_id INTEGER, "
        "to_story_id INTEGER)"
    )
    return conn


class RecentHealthTests(unittest.TestCase):
    def test_clean_recent_window_does_not_breach(self):
        conn = make_conn()
        conn.execute(
            "INSERT INTO stories VALUES (1, 'H', ?, 'https://example.com/a.jpg', 'approved', datetime('now', '-2 hours'))",
            (VALID,),
        )
        conn.execute("INSERT INTO story_index_notes VALUES (1, 'complete')")
        conn.commit()
        health = audit.recent_health(conn)
        self.assertEqual(health["approved"], 1)
        self.assertEqual(health["matchmaker"]["complete_pct"], 100.0)
        self.assertFalse(health["breached"])

    def test_dirty_recent_window_breaches_with_reasons(self):
        conn = make_conn()
        # Below-gate summary + no index note.
        conn.execute(
            "INSERT INTO stories VALUES (1, 'H', 'Short summary text here.', '', 'approved', datetime('now', '-1 hours'))"
        )
        # Breadcrumb leak + http image, complete note but zero connections.
        conn.execute(
            "INSERT INTO stories VALUES (2, 'H2', ?, 'http://example.com/b.jpg', 'approved', datetime('now', '-3 hours'))",
            ("Home / Markets / " + VALID,),
        )
        conn.execute("INSERT INTO story_index_notes VALUES (2, 'complete')")
        # Pending backlog with a summary (stranded awaiting indexing).
        conn.execute(
            "INSERT INTO stories VALUES (3, 'H3', ?, '', 'pending', datetime('now', '-5 hours'))",
            (VALID,),
        )
        conn.commit()
        health = audit.recent_health(conn)
        self.assertEqual(health["approved"], 2)
        self.assertEqual(health["below_gate"], 1)
        self.assertEqual(health["breadcrumb_leaks"], 1)
        self.assertEqual(health["http_images"], 1)
        self.assertEqual(health["matchmaker"]["complete"], 1)
        self.assertEqual(health["matchmaker"]["complete_zero_connections"], 1)
        self.assertEqual(health["matchmaker"]["without_note"], 1)
        self.assertEqual(health["pending_with_summary_backlog"], 1)
        self.assertTrue(health["breached"])
        self.assertIn("breadcrumb_leaks>0", health["breach_reasons"])
        self.assertIn("matchmaker_complete_rate<80%", health["breach_reasons"])


if __name__ == "__main__":
    unittest.main()
