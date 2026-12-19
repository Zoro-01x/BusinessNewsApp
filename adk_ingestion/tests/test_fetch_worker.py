"""Worker 1 (Fetch) checks — no network, fake feeds only.

Run from BusinessNewsApp/:  python adk_ingestion/tests/test_fetch_worker.py
"""

import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from adk_ingestion.fetch_worker import Source, normalize_entry, run_fetch  # noqa: E402

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


def entry(title="Story One", link="https://example.com/a?utm_source=x", guid="g1", **kw):
    base = {
        "title": title,
        "link": link,
        "id": guid,
        "summary": "summary text",
        "published_parsed": (2026, 12, 15, 9, 30, 0, 0, 0, 0),
    }
    base.update(kw)
    return base


def feed_of(entries):
    return SimpleNamespace(entries=entries)


class TestNormalizeEntry(unittest.TestCase):
    def test_date_format_and_image_source_rss(self):
        e = entry(media_content=[{"url": "https://img.example/x.jpg", "medium": "image"}])
        rec = normalize_entry(e, Source(rss_url="https://f.example/rss", name="Src", id=3))
        self.assertIsNotNone(rec)
        self.assertRegex(rec["published_at"], DATE_RE)
        self.assertEqual(rec["published_at"], "2026-12-15 09:30:00")
        self.assertEqual(rec["image_url"], "https://img.example/x.jpg")
        self.assertEqual(rec["image_source"], "rss")
        self.assertEqual(rec["source_name"], "Src")

    def test_image_source_og_via_injected_fetcher(self):
        rec = normalize_entry(
            entry(),
            Source(rss_url="https://f.example/rss", name="Src"),
            og_fetcher=lambda e, link: ("https://img.example/og.jpg", "og:image", "2026-12-15 09:31:00"),
        )
        self.assertEqual(rec["image_source"], "og:image")
        self.assertEqual(rec["image_url"], "https://img.example/og.jpg")

    def test_incomplete_entry_rejected(self):
        src = Source(rss_url="https://f.example/rss")
        self.assertIsNone(normalize_entry({"link": "https://x.example/1"}, src))
        self.assertIsNone(normalize_entry({"title": "Only title"}, src))


class TestRunFetch(unittest.TestCase):
    def test_every_source_attempted_and_dead_feed_does_not_kill_run(self):
        calls = []
        feeds = {
            "good1": feed_of([entry()]),
            "good2": feed_of([entry(title="Two", link="https://example.com/b", guid="g2")]),
        }

        def fetch_fn(url):
            calls.append(url)
            if url == "dead":
                raise RuntimeError("connection refused")
            return feeds[url]

        sources = [
            Source(rss_url="good1", name="Good1"),
            Source(rss_url="dead", name="Dead"),
            Source(rss_url="good2", name="Good2"),
        ]
        result = run_fetch(sources, fetch_fn=fetch_fn, sleep_fn=lambda s: None, max_attempts=3)
        self.assertEqual(calls.count("dead"), 3)  # retried, then recorded
        self.assertIn("good1", calls)
        self.assertIn("good2", calls)
        by_name = {r["source_name"]: r for r in result["sources"]}
        self.assertTrue(by_name["Dead"]["attempted"])
        self.assertEqual(by_name["Dead"]["errors"], 1)
        self.assertEqual(by_name["Dead"]["attempts"], 3)
        self.assertEqual(result["totals"]["new"], 2)
        self.assertEqual(result["totals"]["sources_attempted"], 3)

    def test_retry_then_success(self):
        state = {"n": 0}

        def flaky(url):
            state["n"] += 1
            if state["n"] < 3:
                return None
            return feed_of([entry()])

        sleeps = []
        result = run_fetch(
            [Source(rss_url="flaky", name="Flaky")],
            fetch_fn=flaky, sleep_fn=sleeps.append, max_attempts=3,
        )
        self.assertEqual(result["sources"][0]["attempts"], 3)
        self.assertEqual(result["totals"]["new"], 1)

    def test_idempotent_second_run_zero_new(self):
        feeds = {"f": feed_of([
            entry(),
            entry(title="Two", link="https://example.com/b?utm_medium=y", guid="g2"),
        ])}
        fetch_fn = lambda url: feeds[url]  # noqa: E731
        run1 = run_fetch([Source(rss_url="f", name="F")], fetch_fn=fetch_fn, sleep_fn=lambda s: None)
        store_keys = {r["dedupe_key"] for r in run1["records"]}
        run2 = run_fetch(
            [Source(rss_url="f", name="F")],
            exists_fn=lambda key, guid: key in store_keys,
            fetch_fn=fetch_fn, sleep_fn=lambda s: None,
        )
        self.assertEqual(run1["totals"]["new"], 2)
        self.assertEqual(run2["totals"]["new"], 0)
        self.assertEqual(run2["totals"]["duplicates"], 2)

    def test_utm_variant_is_duplicate_within_run(self):
        feeds = {"f": feed_of([
            entry(link="https://example.com/a?utm_source=x", guid="g1"),
            entry(title="Same story other params", link="https://example.com/a/", guid="g9"),
        ])}
        result = run_fetch([Source(rss_url="f")], fetch_fn=lambda u: feeds[u], sleep_fn=lambda s: None)
        self.assertEqual(result["totals"]["new"], 1)
        self.assertEqual(result["totals"]["duplicates"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
