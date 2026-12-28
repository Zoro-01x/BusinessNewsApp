"""Nine-dot and Connect-the-Dots analysis endpoints."""

import json
from typing import List

from fastapi import APIRouter, HTTPException

from analyse import AnalysisError, StoryNotFoundError, analyse_story
from connect_dots import ConnectDotsError, StoriesNotFoundError, connect_dots
from database import db_connection

router = APIRouter()


@router.get("/api/stories/{story_id}/analysis", response_model=dict)
async def get_story_analysis(story_id: int):
    """Return the saved nine-dot analysis for a single story, if any."""
    with db_connection() as conn:
        row = conn.execute(
            "SELECT id, dots_json, strategic_lens, sources_json, created_at, version "
            "FROM analyses "
            "WHERE story_id = ? AND (story_ids IS NULL OR story_ids = '[]') "
            "ORDER BY version DESC, id DESC LIMIT 1",
            (story_id,),
        ).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="No analysis saved yet")

    dots = json.loads(row["dots_json"]) if row["dots_json"] else []
    if not isinstance(dots, list):
        raise HTTPException(status_code=404, detail="No nine-dot analysis saved yet")

    return {
        "analysis_id": row["id"],
        "story_id": story_id,
        "dots": dots,
        "strategic_lens": row["strategic_lens"],
        "sources": json.loads(row["sources_json"]) if row["sources_json"] else [],
        "created_at": row["created_at"],
        "version": row["version"],
    }


@router.post("/api/stories/{story_id}/analyse-9dot", response_model=dict)
async def analyse_story_endpoint(story_id: int):
    """Generate, validate, and save a nine-dot analysis for a story."""
    try:
        return analyse_story(story_id)
    except StoryNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AnalysisError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/api/stories/connect-dots", response_model=dict)
async def connect_dots_endpoint(story_ids: List[int]):
    """Generate a multi-story 'Connect the Dots' analysis."""
    try:
        return connect_dots(story_ids)
    except StoriesNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConnectDotsError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
