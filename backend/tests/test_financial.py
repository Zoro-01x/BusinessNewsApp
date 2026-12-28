"""Financial monitor checks: NSE/BSE/RBI connectors with fake fetchers.

No network. Uses an in-memory/temp SQLite DB only.
"""

import os
import sqlite3
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import financial  # noqa: E402


def make_conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    financial.ensure_table(conn)
    return conn


def nse_item(**kw):
    item = {
        "seq_id": "106888275",
        "symbol": "AJAXENGG",
        "sm_name": "Ajax Engineering Limited",
        "smIndustry": "Finance",
        "desc": "Outcome of Board Meeting",
        "attchmntText": "Ajax Engineering Limited has informed the Exchange regarding Outcome of Board Meeting",
        "attchmntFile": "https://nsearchives.nseindia.in/corporate/example.pdf",
        "exchdisstime": "16-Dec-2026 10:03:42",
        "an_dt": "16-Dec-2026 10:03:42",
    }
    item.update(kw)
    return item


class TestFinancial(unittest.TestCase):
    def test_nse_ist_converted_to_utc_storage_and_latency(self):
        conn = make_conn()
        detected = datetime(2026, 12, 16, 4, 40, 0)  # UTC storage format
        result = financial.poll_nse(conn, fetch_fn=lambda: [nse_item()], detected_at=detected)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["inserted"], 1)
        row = conn.execute("SELECT * FROM financial_events").fetchone()
        # 10:03:42 IST -> 04:33:42 UTC
        self.assertEqual(row["published_at"], "2026-12-16 04:33:42")
        self.assertEqual(row["published_local"], "16-Dec-2026 10:03:42")
        self.assertEqual(row["ticker"], "AJAXENGG")
        self.assertEqual(row["company_name"], "Ajax Engineering Limited")
        self.assertEqual(row["latency_seconds"], 378)

    def test_nse_dedupe_second_poll_inserts_zero(self):
        conn = make_conn()
        fetch = lambda: [nse_item()]  # noqa: E731
        first = financial.poll_nse(conn, fetch_fn=fetch)
        second = financial.poll_nse(conn, fetch_fn=fetch)
        self.assertEqual(first["inserted"], 1)
        self.assertEqual(second["inserted"], 0)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM financial_events").fetchone()[0], 1)

    def test_classification_earnings_surprise_is_critical(self):
        category, urgency, score = financial.classify_event(
            "Company reported quarterly earnings profit missed guidance and shares plunge"
        )
        self.assertEqual(category, "earnings")
        self.assertEqual(urgency, "CRITICAL")
        self.assertGreaterEqual(score, 40)

    def test_classification_merger_high(self):
        category, urgency, _ = financial.classify_event("Board approved acquisition of 100 percent equity stake")
        self.assertEqual(urgency, "HIGH")

    def test_dead_source_never_blocks_others(self):
        conn = make_conn()
        results = financial.poll_all(
            conn,
            fetchers={
                "NSE": lambda: [nse_item()],
                "BSE": lambda: (_ for _ in ()).throw(RuntimeError("HTTP 403")),
                "RBI": lambda: (_ for _ in ()).throw(RuntimeError("no links")),
            },
        )
        by_source = {r["source"]: r for r in results}
        self.assertTrue(by_source["NSE"]["ok"])
        self.assertEqual(by_source["NSE"]["inserted"], 1)
        self.assertFalse(by_source["BSE"]["ok"])
        self.assertFalse(by_source["RBI"]["ok"])

    def test_ist_parser(self):
        utc, local = financial.parse_nse_local("16-Dec-2026 10:05:15")
        self.assertEqual(utc, "2026-12-16 04:35:15")
        self.assertEqual(local, "16-Dec-2026 10:05:15")


if __name__ == "__main__":
    unittest.main()
