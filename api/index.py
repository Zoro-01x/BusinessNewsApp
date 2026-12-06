"""Vercel serverless entry point exposing the BusinessNewsApp FastAPI app.

On Vercel's read-only filesystem, the committed SQLite DB is copied to /tmp
(writable) on each cold start so stories persist across invocations.
"""
import os
import shutil

# Copy pre-populated DB from the committed repo to /tmp (writable on Vercel)
_src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "businessnews.db")
_dst = "/tmp/businessnews.db"
if os.path.exists(_src) and not os.path.exists(_dst):
    shutil.copy2(_src, _dst)
os.environ.setdefault("BUSINESSNEWS_DB_PATH", _dst)

import sys  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.main import app  # noqa: E402

__all__ = ["app"]
