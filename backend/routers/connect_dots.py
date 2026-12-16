"""Connect-the-Dots endpoint kept separate from removed single-story 9-dot analysis."""

from typing import List

from fastapi import APIRouter, HTTPException

from connect_dots import ConnectDotsError, StoriesNotFoundError, connect_dots

router = APIRouter()


@router.post("/api/stories/connect-dots", response_model=dict)
async def connect_dots_endpoint(story_ids: List[int]):
    """Generate a multi-story Connect-the-Dots analysis."""
    try:
        return connect_dots(story_ids)
    except StoriesNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConnectDotsError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
