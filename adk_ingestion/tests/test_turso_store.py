"""Turso store checks with a fake libSQL client — no network, no account.

Run from BusinessNewsApp/:  python adk_ingestion/tests/test_turso_store.py
"""

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from adk_ingestion.turso_store import TursoNotConfigured, TursoStore  # noqa: E402


class FakeResult:
    def __init__(self, rows):
        self.rows = rows


class FakeClient:
    def __init__(self, existing_keys=()):
        self.existing_keys = set(existing_keys)
        self.calls = []
        self._next_id = 100

    def execute(self, sql, args=()):
        args = list(args)
        self.calls.append((sql, args))
        if "FROM story_dedup" in sql:
            return FakeResult([(1,)] if args and args[0] in self.existing_keys else [])
        if "last_insert_rowid" in sql:
            return FakeResult([(self._next_id,)])
        if sql.startswith("INSERT INTO stories"):
            self._next_id += 1
        return FakeResult([])


def sample_record(**kw):
    rec = {
        "title": "RBI cuts repo rate",
        "summary_60": "RBI cut repo rate by 25 basis points as inflation cooled.",
        "source_url": "https://example.com/rbi",
        "link": "https://example.com/rbi",
        "source_name": "Reuters",
        "author": "",
        "published_at": "2026-12-15 09:30:00",
        "body_text": "Reserve Bank of India cut repo rate.",
        "description": "Reserve Bank of India cut repo rate.",
        "image_url": "",
        "image_source": "none",
        "image_fetched_at": "",
        "category_slug": "business-economy",
        "subcategory_slug": "rbi-banking",
        "taxonomy_version": 2,
        "impact_tags": ["repo-rate"],
        "dedupe_key": "key-rbi",
    }
    rec.update(kw)
    return rec


class TestTursoStore(unittest.TestCase):
    def test_exists_true_and_false(self):
        store = TursoStore(client=FakeClient(existing_keys={"known"}))
        self.assertTrue(store.exists("known"))
        self.assertFalse(store.exists("unknown"))
        self.assertFalse(store.exists(""))

    def test_store_records_inserts_story_and_dedup(self):
        client = FakeClient()
        store = TursoStore(client=client)
        result = store.store_records([sample_record(), sample_record(title="Second", dedupe_key="key2")])
        self.assertEqual(result, {"stored": 2})
        story_inserts = [c for c in client.calls if c[0].startswith("INSERT INTO stories")]
        dedup_inserts = [c for c in client.calls if c[0].startswith("INSERT INTO story_dedup")]
        self.assertEqual(len(story_inserts), 2)
        self.assertEqual(len(dedup_inserts), 2)
        self.assertEqual(story_inserts[0][1][0], "RBI cuts repo rate")
        self.assertEqual(dedup_inserts[0][1][1], "key-rbi")
        self.assertEqual(dedup_inserts[1][1][1], "key2")

    def test_record_run_inserts_ingestion_run(self):
        client = FakeClient()
        TursoStore(client=client).record_run(
            source_id=7, status="completed", articles_found=10,
            articles_processed=3, errors_count=1, error_details="boom",
            started_at="2026-12-15 09:00:00",
        )
        sql, args = client.calls[0]
        self.assertIn("INSERT INTO ingestion_runs", sql)
        self.assertEqual(args[0], 7)
        self.assertEqual(args[7], "completed")

    def test_import_seed_copies_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "seed.db")
            con = sqlite3.connect(path)
            con.execute("CREATE TABLE stories (id INTEGER PRIMARY KEY, headline TEXT)")
            con.execute("CREATE TABLE sources (id INTEGER PRIMARY KEY, name TEXT)")
            con.executemany("INSERT INTO stories VALUES (?, ?)", [(1, "One"), (2, "Two")])
            con.execute("INSERT INTO sources VALUES (1, 'Reuters')")
            con.commit()
            con.close()
            client = FakeClient()
            counts = TursoStore(client=client).import_seed(path, tables=("stories", "sources"))
            self.assertEqual(counts, {"stories": 2, "sources": 1})
            inserts = [c for c in client.calls if c[0].startswith("INSERT INTO")]
            self.assertEqual(len(inserts), 3)

    def test_from_env_missing_raises(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(TursoNotConfigured):
                TursoStore.from_env()

    def test_from_env_reads_url_and_token(self):
        with patch.dict(os.environ, {"TURSO_URL": "libsql://x.turso.io", "TURSO_TOKEN": "tok"}):
            store = TursoStore.from_env()
            self.assertEqual(store.url, "libsql://x.turso.io")
            self.assertEqual(store.token, "tok")


class TestPipelineStoreWiring(unittest.TestCase):
    def test_pipeline_calls_store_fn_with_finished_records(self):
        from adk_ingestion.pipeline import run_pipeline

        feeds = {"f": SimpleNamespace(entries=[{
            "title": "RBI cuts repo rate by 25 basis points",
            "link": "https://example.com/rbi-cut",
            "id": "n1",
            "summary": "Reserve Bank of India cut repo rate as inflation cooled.",
            "published_parsed": (2026, 12, 15, 9, 30, 0, 0, 0, 0),
        }])}
        stored = {}

        def store_fn(records):
            stored["count"] = len(records)
            return {"stored": len(records)}

        result = run_pipeline(
            [{"rss_url": "f", "name": "Reuters", "id": 1}],
            fetch_fn=lambda u: feeds[u],
            summarizer=lambda t, b, s: " ".join(["word"] * 10),
            entity_list=["RBI"],
            sleep_fn=lambda s: None,
            store_fn=store_fn,
        )
        self.assertEqual(stored["count"], 1)
        self.assertEqual(result["store"], {"stored": 1})


if __name__ == "__main__":
    unittest.main(verbosity=2)
