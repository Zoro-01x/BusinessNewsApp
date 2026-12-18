"""Business News App - FastAPI Backend entrypoint."""

from contextlib import asynccontextmanager
import asyncio
import hashlib
import json
import hmac
import os
import sys

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

sys.path.insert(0, os.path.dirname(__file__))

from config import FRONTEND_DIR, get_section
from database import db_connection, init_app_db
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
    if request.url.path == "/stories/events":
        return await call_next(request)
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


async def _story_event_stream(request: Request):
    """Stream newly approved story IDs; clients fetch full records through /stories."""
    def latest_id():
        with db_connection() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(id), 0) FROM stories WHERE moderation_status = 'approved'"
            ).fetchone()
        return int(row[0] or 0)

    try:
        cursor = int(request.headers.get("last-event-id", "0") or 0)
    except ValueError:
        cursor = 0
    if cursor <= 0:
        cursor = await asyncio.to_thread(latest_id)
    yield f"id: {cursor}\\nevent: ready\\ndata: {{}}\\n\\n"
    yield "retry: 3000\\n\\n"
    last_heartbeat = asyncio.get_running_loop().time()
    while not await request.is_disconnected():
        try:
            def pending_ids(after_id):
                with db_connection() as conn:
                    rows = conn.execute(
                        "SELECT id FROM stories WHERE id > ? AND moderation_status = 'approved' "
                        "ORDER BY id ASC LIMIT 100",
                        (after_id,),
                    ).fetchall()
                return [int(row[0]) for row in rows]

            ids = await asyncio.to_thread(pending_ids, cursor)
            if ids:
                cursor = ids[-1]
                payload = json.dumps({"ids": ids}, separators=(",", ":"))
                yield f"id: {cursor}\nevent: stories\ndata: {payload}\n\n"
            now = asyncio.get_running_loop().time()
            if now - last_heartbeat >= 15:
                yield ": keep-alive\n\n"
                last_heartbeat = now
        except Exception:
            # Keep the connection recoverable; EventSource reconnects automatically.
            yield "event: stream-error\ndata: {}\n\n"
        await asyncio.sleep(5)


@app.get("/stories/events")
async def story_events(request: Request):
    """Server-sent events for newly approved stories (5-second DB change check)."""
    return StreamingResponse(
        _story_event_stream(request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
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
