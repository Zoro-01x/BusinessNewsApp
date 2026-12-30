"""Regression tests for the Turso SQLite compatibility adapter."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from turso_conn import TursoConnection


def _cell(kind, value):
    return {"type": kind, "value": str(value)}


class TursoPragmaTests(unittest.TestCase):
    def test_table_info_rows_preserve_column_names_and_values(self):
        conn = TursoConnection("https://example.turso.io", "unused")
        columns = ["cid", "name", "type", "notnull", "dflt_value", "pk"]
        rows = [
            [
                _cell("integer", 0),
                _cell("text", "story_id"),
                _cell("text", "INTEGER"),
                _cell("integer", 0),
                _cell("null", None),
                _cell("integer", 1),
            ],
            [
                _cell("integer", 1),
                _cell("text", "status"),
                _cell("text", "TEXT"),
                _cell("integer", 1),
                _cell("text", "'pending'"),
                _cell("integer", 0),
            ],
        ]
        conn.post_pipeline = lambda _requests: [{
            "cols": [{"name": name} for name in columns],
            "rows": rows,
        }]

        result = conn.execute("PRAGMA table_info(story_index_notes)").fetchall()

        self.assertEqual([row["name"] for row in result], ["story_id", "status"])
        self.assertEqual([row[1] for row in result], ["story_id", "status"])
        self.assertEqual(result[0]["pk"], 1)
        self.assertEqual(result[1]["notnull"], 1)


if __name__ == "__main__":
    unittest.main()
