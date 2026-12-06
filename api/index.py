"""Vercel serverless entry point exposing the BusinessNewsApp FastAPI app.

The SQLite DB (data/businessnews.db) is committed to the repo and opened
read-only on Vercel's read-only filesystem via BUSINESSNEWS_READ_ONLY=1.
Stories are pre-populated; they persist across cold starts because the DB
file is part of the deployment.
"""
import os

import sys  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.main import app  # noqa: E402

__all__ = ["app"]
