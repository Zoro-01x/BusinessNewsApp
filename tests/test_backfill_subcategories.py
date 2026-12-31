"""Unit tests for the deterministic zero-LLM subcategory backfill.

Covers scripts/backfill_subcategories.py: legacy RSS subtopic mapping into
v5 subcategories (Markets/Stocks, Technology/AI), skip rules for already
filled / unmappable / wrong-parent rows, and an end-to-end SQLite apply.
"""
import importlib.util
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _load_backfill():
    spec = importlib.util.spec_from_file_location(
        "backfill_subcategories", ROOT_DIR / "scripts" / "backfill_subcategories.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


backfill = _load_backfill()


def _row(id_, primary, legacy, subs="[]"):
    return {
        "id": id_,
        "rss_category_slug": primary,
        "rss_subcategory_slug": legacy,
        "subcategory_slugs": subs,
    }


class PlanUpdatesTests(unittest.TestCase):
    def test_markets_stocks_legacy_maps_to_stocks_markets(self):
        updates, stats = backfill.plan_updates([_row(1, "markets-finance", "stocks")])
        self.assertEqual([(u[0], u[1]) for u in updates], [(1, "stocks-markets")])
        self.assertEqual(json.loads(updates[0][2]), ["stocks-markets"])
        self.assertEqual(stats["planned"], 1)

    def test_technology_ai_legacy_maps_to_artificial_intelligence(self):
        updates, _ = backfill.plan_updates([_row(2, "technology", "ai")])
        self.assertEqual([(u[0], u[1]) for u in updates], [(2, "artificial-intelligence")])

    def test_v5_native_legacy_slug_is_kept(self):
        updates, _ = backfill.plan_updates(
            [_row(3, "technology", "artificial-intelligence")]
        )
        self.assertEqual([u[1] for u in updates], ["artificial-intelligence"])

    def test_already_filled_rows_are_skipped(self):
        updates, stats = backfill.plan_updates(
            [_row(4, "technology", "ai", '["semiconductors-ev"]')]
        )
        self.assertEqual(updates, [])
        self.assertEqual(stats["already_filled"], 1)

    def test_unmappable_legacy_is_skipped_not_stuffed(self):
        updates, stats = backfill.plan_updates(
            [_row(5, "markets-finance", "weather-disaster")]
        )
        self.assertEqual(updates, [])
        self.assertEqual(stats["skipped_unmapped"], 1)

    def test_wrong_parent_mapping_is_skipped(self):
        # "ai" maps to artificial-intelligence, whose parent is technology,
        # so a markets-finance story must not receive it.
        updates, _ = backfill.plan_updates([_row(6, "markets-finance", "ai")])
        self.assertEqual(updates, [])

    def test_unknown_primary_is_skipped(self):
        updates, _ = backfill.plan_updates([_row(7, "no-such-category", "stocks")])
        self.assertEqual(updates, [])

    def test_null_subs_and_empty_legacy_handling(self):
        updates, stats = backfill.plan_updates(
            [
                _row(8, "markets-finance", "rbi-banking", None),
                _row(9, "sports", "", ""),
            ]
        )
        self.assertEqual([(u[0], u[1]) for u in updates], [(8, "banking-rbi")])
        self.assertEqual(stats["skipped_unmapped"], 1)


class SqliteRoundTripTests(unittest.TestCase):
    def _make_db(self, path):
        conn = sqlite3.connect(str(path))
        conn.execute(
            "CREATE TABLE stories (id INTEGER PRIMARY KEY, moderation_status TEXT, "
            "rss_category_slug TEXT, rss_subcategory_slug TEXT, subcategory_slugs TEXT)"
        )
        conn.executemany(
            "INSERT INTO stories VALUES (?, 'approved', ?, ?, ?)",
            [
                (1, "markets-finance", "stocks", "[]"),
                (2, "technology", "ai", "[]"),
                (3, "technology", "gadgets", '["gadgets-devices"]'),
                (4, "business-economy", "unknown-legacy", "[]"),
            ],
        )
        conn.commit()
        conn.close()

    def test_apply_is_idempotent_and_guarded(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "stories.db"
            self._make_db(db)
            self.assertEqual(backfill.run_local(db, apply=True, limit=0), 0)
            conn = sqlite3.connect(str(db))
            try:
                rows = dict(conn.execute("SELECT id, subcategory_slugs FROM stories"))
            finally:
                conn.close()
            self.assertEqual(json.loads(rows[1]), ["stocks-markets"])
            self.assertEqual(json.loads(rows[2]), ["artificial-intelligence"])
            self.assertEqual(json.loads(rows[3]), ["gadgets-devices"])
            self.assertEqual(rows[4], "[]")
            # Second run: everything mappable is already filled -> no writes.
            self.assertEqual(backfill.run_local(db, apply=True, limit=0), 0)
            conn = sqlite3.connect(str(db))
            try:
                rows2 = dict(conn.execute("SELECT id, subcategory_slugs FROM stories"))
            finally:
                conn.close()
            self.assertEqual(rows, rows2)


if __name__ == "__main__":
    unittest.main()
