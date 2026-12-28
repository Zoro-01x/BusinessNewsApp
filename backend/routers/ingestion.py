"""RSS ingestion and source management endpoints."""

import sqlite3
from typing import List, Optional

from fastapi import APIRouter, HTTPException

from database import db_connection
from ingestion import ingest_feed

router = APIRouter()


@router.post("/ingest")
async def ingest_news(source_url: Optional[str] = None):
    """Ingest news from RSS feeds. If source_url provided, ingest only that source."""
    with db_connection() as conn:
        if source_url:
            sources = conn.execute(
                "SELECT id, name, rss_url FROM sources WHERE rss_url = ? AND enabled = 1",
                (source_url,),
            ).fetchall()
        else:
            sources = conn.execute(
                "SELECT id, name, rss_url FROM sources WHERE enabled = 1"
            ).fetchall()

    results = []
    for source in sources:
        result = ingest_feed(source["id"], source["rss_url"], source["name"])
        results.append({
            "source_id": source["id"],
            "source_name": source["name"],
            **result,
        })

    return {"ingestion_results": results}


@router.post("/sources")
async def add_source(name: str, rss_url: str, website_url: Optional[str] = None):
    """Add a new RSS source."""
    with db_connection() as conn:
        try:
            cursor = conn.execute(
                "INSERT INTO sources (name, website_url, rss_url) VALUES (?, ?, ?)",
                (name, website_url, rss_url),
            )
            conn.commit()
            return {"id": cursor.lastrowid, "name": name, "rss_url": rss_url, "status": "added"}
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=400, detail="Source URL already exists") from exc


@router.get("/sources", response_model=List[dict])
async def get_sources():
    """Get all configured RSS sources."""
    with db_connection() as conn:
        rows = conn.execute("SELECT * FROM sources ORDER BY name").fetchall()
    return [dict(row) for row in rows]
