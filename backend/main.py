"""Business News App - FastAPI Backend entrypoint."""

from contextlib import asynccontextmanager
import os
import sys

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

sys.path.insert(0, os.path.dirname(__file__))

from config import FRONTEND_DIR, get_section
from database import init_app_db
from poller import start_poller_thread
from routers import analysis, ingestion, moderation, stories, system
from routers.stories import story_sort_datetime  # re-exported for callers/tests


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize database on startup and manage background news polling."""
    init_app_db()
    # Skip background poller on serverless (data is ephemeral per cold start;
    # the pre-populated DB is copied to /tmp on each start by api/index.py).
    stop_event = None
    if os.environ.get("VERCEL") != "1":
        _, stop_event = start_poller_thread()
    try:
        yield
    finally:
        if stop_event is not None:
            stop_event.set()


app_cfg = get_section("app")
app = FastAPI(
    title="BusinessNewsApp API",
    description=app_cfg.get("description", "InShorts-style news aggregator for entrepreneurs and businessmen"),
    version=app_cfg.get("version", "0.1.0"),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if FRONTEND_DIR.exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIR)), name="frontend-assets")

app.include_router(system.router)
app.include_router(stories.router)
app.include_router(analysis.router)
app.include_router(ingestion.router)
app.include_router(moderation.router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=str(app_cfg.get("host", "0.0.0.0")),
        port=int(app_cfg.get("port", 8000)),
    )
