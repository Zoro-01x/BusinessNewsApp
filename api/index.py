"""Vercel serverless entry point exposing the BusinessNewsApp FastAPI app.

Two data modes:
- BUSINESSNEWS_DB=turso: the app reads/writes the hosted Turso database
  directly (TURSO_URL / TURSO_TOKEN from Vercel env vars); no local copy.
- default: the committed SQLite DB is copied to /tmp (writable) on each
  cold start so stories persist across invocations.
"""
import os
import shutil

_USE_TURSO = os.environ.get("BUSINESSNEWS_DB", "").strip().lower() == "turso"

_src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "businessnews.db")
_dst = "/tmp/businessnews.db"
if not _USE_TURSO:
    # Copy pre-populated DB from the committed repo to /tmp (writable on Vercel)
    if os.path.exists(_src) and not os.path.exists(_dst):
        shutil.copy2(_src, _dst)
    if os.path.exists(_src):
        os.environ.setdefault("BUSINESSNEWS_SKIP_INIT", "1")
os.environ.setdefault("BUSINESSNEWS_DB_PATH", _dst)

import sys  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.main import app  # noqa: E402

__all__ = ["app"]
