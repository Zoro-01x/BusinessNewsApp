"""Business News App - FastAPI Backend entrypoint."""

from contextlib import asynccontextmanager
import hashlib
import hmac
import os
import sys

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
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
    # Vercel: api/index.py copies a pre-initialized DB to /tmp and sets
    # BUSINESSNEWS_SKIP_INIT=1 — skipping seed/backfill keeps cold starts lean.
    # Turso mode also skips init: the hosted DB is already seeded/migrated.
    if os.environ.get("BUSINESSNEWS_SKIP_INIT") != "1" and not os.environ.get("BUSINESSNEWS_DB", "").strip().lower() == "turso":
        init_app_db()
    # Disable the in-process poller when ingestion is owned by an external
    # scheduler (GitHub Actions in production). This prevents every web
    # instance from starting a competing RSS ingestion loop.
    stop_event = None
    poller_disabled = (
        os.environ.get("VERCEL") == "1"
        or os.environ.get("BUSINESSNEWS_DISABLE_POLLER", "").strip() == "1"
    )
    if not poller_disabled:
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


@app.middleware("http")
async def require_admin_token(request: Request, call_next):
    """Write/moderation endpoints need X-Admin-Token == $ADMIN_TOKEN.

    The deployed site is public: without this, anyone could add RSS
    sources, trigger ingests, or approve/reject moderated stories.
    Fail-closed: when ADMIN_TOKEN is unset every protected route is 401
    (the public frontend only uses GETs, so readers are unaffected).
    """
    path = request.url.path
    protected = (
        request.method not in ("GET", "HEAD", "OPTIONS")
        or path.startswith("/moderation")
        or path in ("/stats", "/ops/status")
    )
    if not protected:
        return await call_next(request)
    expected = os.environ.get("ADMIN_TOKEN", "")
    provided = request.headers.get("x-admin-token", "")
    if not expected or not hmac.compare_digest(provided, expected):
        return JSONResponse({"detail": "admin token required"}, status_code=401)
    return await call_next(request)

@app.middleware("http")
async def cache_get_responses(request: Request, call_next):
    """Cache headers + ETag conditional GETs for public read endpoints.

    Financial alerts are explicitly no-store so critical alerts never wait
    behind a general-news cache.
    """
    response = await call_next(request)
    if request.method != "GET":
        return response
    path = request.url.path
    if path.startswith("/financial-events") or path == "/health":
        response.headers["Cache-Control"] = "no-store"
        return response
    if path in ("/categories", "/industries", "/sources"):
        cache_control = "public, max-age=300, s-maxage=300, stale-while-revalidate=120"
    elif path == "/stories" or path.startswith("/stories/"):
        cache_control = "public, max-age=10, s-maxage=10, stale-while-revalidate=30"
    elif path == "/ops/status":
        cache_control = "public, max-age=5, s-maxage=5, stale-while-revalidate=10"
    else:
        return response
    response.headers["Cache-Control"] = cache_control
    try:
        body = b""
        async for chunk in response.body_iterator:
            body += chunk
    except Exception:
        return response
    rebuilt = Response(content=body, status_code=response.status_code, headers=dict(response.headers))
    if not body or response.status_code != 200:
        return rebuilt
    etag = '"' + hashlib.sha256(body).hexdigest()[:32] + '"'
    rebuilt.headers["ETag"] = etag
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": cache_control})
    return rebuilt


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
