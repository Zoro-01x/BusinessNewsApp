"""Deterministic zero-LLM backfill of subcategory_slugs.

Batch 3 AI classification populates ``stories.subcategory_slugs`` at ingest
time, but stories approved before that rollout carry ``[]``/NULL there even
though they do have a primary category and a legacy RSS subtopic
(``rss_category_slug`` / ``rss_subcategory_slug``). Subcategory filters
(Any / In-both) therefore return nothing for the existing corpus.

This script derives 0-1 subcategories per story purely from stored fields:

* ``LEGACY_SUBCATEGORY_MAP`` translating the legacy RSS subtopic slug to its
  v5 subcategory (only when that subcategory belongs to the story's primary
  category), else
* the legacy slug itself when it already is a v5 subcategory of the primary.

Rows whose legacy slug does not map are left untouched (never stuffed into a
default subcategory). Dry-run by default; pass ``--apply`` to write. The
UPDATE is guarded on ``subcategory_slugs`` still being empty, so re-runs and
races with ingestion are harmless.

Usage:
    python scripts/backfill_subcategories.py [--db PATH] [--apply] [--limit N]
    TURSO_URL=... TURSO_TOKEN=... python scripts/backfill_subcategories.py --turso [--apply]
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from ai_taxonomy import (  # noqa: E402
    LEGACY_SUBCATEGORY_MAP,
    SUBCATEGORIES,
    SUBCATEGORY_PARENT,
    _normalise_slug,
)

SELECT_SQL = (
    "SELECT id, rss_category_slug, rss_subcategory_slug, subcategory_slugs "
    "FROM stories WHERE moderation_status = 'approved'"
)
UPDATE_SQL = (
    "UPDATE stories SET subcategory_slugs = ? WHERE id = ? "
    "AND (subcategory_slugs IS NULL OR trim(subcategory_slugs) IN ('', '[]'))"
)


def _existing_subs(raw) -> list:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        return [str(x) for x in raw if x]
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return [str(x) for x in parsed if x] if isinstance(parsed, list) else []


def mapped_subcategory(primary_slug, legacy_slug):
    """Return the single v5 subcategory for a (primary, legacy) pair, or None."""
    primary = _normalise_slug(primary_slug)
    if primary not in SUBCATEGORIES:
        return None
    legacy = _normalise_slug(legacy_slug)
    mapped = LEGACY_SUBCATEGORY_MAP.get(legacy)
    if mapped and SUBCATEGORY_PARENT.get(mapped) == primary:
        return mapped
    if legacy in SUBCATEGORIES[primary]:
        return legacy
    return None


def plan_updates(rows):
    """rows: dicts with id/rss_category_slug/rss_subcategory_slug/subcategory_slugs.

    Returns (updates, stats) where updates is a list of (id, slug, json_text).
    """
    updates = []
    stats = Counter()
    for row in rows:
        stats["scanned"] += 1
        if _existing_subs(row.get("subcategory_slugs")):
            stats["already_filled"] += 1
            continue
        slug = mapped_subcategory(
            row.get("rss_category_slug"), row.get("rss_subcategory_slug")
        )
        if not slug:
            stats["skipped_unmapped"] += 1
            continue
        updates.append((int(row["id"]), slug, json.dumps([slug])))
        stats[f"slug:{slug}"] += 1
    stats["planned"] = len(updates)
    return updates, stats


def report(stats, applied_count=None, dry_run=True):
    mode = "DRY-RUN" if dry_run else "APPLIED"
    print(f"[{mode}] scanned={stats['scanned']} already_filled={stats['already_filled']} "
          f"planned={stats['planned']} skipped_unmapped={stats['skipped_unmapped']}")
    for key in sorted(k for k in stats if k.startswith("slug:")):
        print(f"  {key[5:]}: {stats[key]}")
    if applied_count is not None:
        print(f"  rows updated: {applied_count}")


def run_local(db_path, apply, limit):
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in conn.execute(SELECT_SQL)]
        updates, stats = plan_updates(rows)
        if limit:
            updates = updates[:limit]
            stats["planned"] = len(updates)
        applied = 0
        if apply and updates:
            cur = conn.executemany(
                UPDATE_SQL, [(js, sid) for sid, _slug, js in updates]
            )
            applied = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
            conn.commit()
        report(stats, applied if apply else None, dry_run=not apply)
        return 0
    finally:
        conn.close()


def _turso_host(url: str) -> str:
    host = (url or "").strip()
    for prefix in ("libsql://", "https://", "http://"):
        if host.startswith(prefix):
            host = host[len(prefix):]
            break
    return host.rstrip("/")


def _turso_pipeline(host, token, statements):
    """statements: list of (sql, [args]) -> list of result dicts (rows/affected)."""
    requests = [
        {
            "type": "execute",
            "stmt": {
                "sql": sql,
                "args": [{"type": "text", "value": str(a)} for a in args],
            },
        }
        for sql, args in statements
    ]
    requests.append({"type": "close"})
    req = urllib.request.Request(
        f"https://{host}/v2/pipeline",
        data=json.dumps({"requests": requests}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    out = []
    for result in payload.get("results", [])[:-1]:
        inner = result.get("response", {}).get("result", {})
        if "error" in result.get("response", {}):
            raise RuntimeError(f"Turso pipeline error: {result['response']['error']}")
        rows = [
            [None if c.get("type") == "null" else c.get("value") for c in row]
            for row in inner.get("rows", [])
        ]
        out.append({"rows": rows, "affected": inner.get("affected_row_count", 0)})
    return out


def run_turso(apply, limit):
    host = _turso_host(os.environ.get("TURSO_URL", ""))
    token = os.environ.get("TURSO_TOKEN", "")
    if not host or not token:
        print("TURSO_URL / TURSO_TOKEN env vars are required for --turso", file=sys.stderr)
        return 2
    selected = _turso_pipeline(host, token, [(SELECT_SQL, [])])[0]["rows"]
    rows = [
        {
            "id": int(r[0]),
            "rss_category_slug": r[1],
            "rss_subcategory_slug": r[2],
            "subcategory_slugs": r[3],
        }
        for r in selected
    ]
    updates, stats = plan_updates(rows)
    if limit:
        updates = updates[:limit]
        stats["planned"] = len(updates)
    applied = 0
    if apply and updates:
        batch = [(UPDATE_SQL, [js, sid]) for sid, _slug, js in updates]
        for i in range(0, len(batch), 100):
            results = _turso_pipeline(host, token, batch[i:i + 100])
            applied += sum(int(r["affected"] or 0) for r in results)
    report(stats, applied if apply else None, dry_run=not apply)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(ROOT / "data" / "businessnews.db"),
                        help="Local SQLite path (ignored with --turso)")
    parser.add_argument("--turso", action="store_true", help="Target Turso via TURSO_URL/TURSO_TOKEN")
    parser.add_argument("--apply", action="store_true", help="Write updates (default: dry-run)")
    parser.add_argument("--limit", type=int, default=0, help="Cap planned updates (testing)")
    args = parser.parse_args(argv)
    if args.turso:
        return run_turso(args.apply, args.limit)
    return run_local(args.db, args.apply, args.limit)


if __name__ == "__main__":
    raise SystemExit(main())
