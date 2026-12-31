"""Wordds API - FastAPI backend entrypoint."""

from contextlib import asynccontextmanager
import hashlib
import hmac
import json
import logging
import os
import re
import sys
import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

sys.path.insert(0, os.path.dirname(__file__))

from config import FRONTEND_DIR, get_section
from database import init_app_db
from poller import start_poller_thread
from routers import analysis, ingestion, moderation, reports, stories, system
from routers.stories import story_sort_datetime  # re-exported for callers/tests


RATE_LIMIT_WINDOW_SECONDS = 60
RATE_LIMIT_MAX_POSTS = 30
RATE_LIMIT_MAX_CLIENTS = 2048
RATE_LIMIT_EXEMPT_PATHS = frozenset({"/ingest", "/health"})


class JsonRequestFormatter(logging.Formatter):
    """Emit request events as compact JSON without request headers or bodies."""

    def format(self, record):
        return json.dumps(
            getattr(record, "request_event", {"event": record.getMessage()}),
            separators=(",", ":"),
            sort_keys=True,
        )


request_logger = logging.getLogger("wordds.request")
request_logger.setLevel(logging.INFO)
request_logger.propagate = False
if not request_logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonRequestFormatter())
    request_logger.addHandler(handler)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize database on startup and manage background news polling."""
    # Vercel: api/index.py copies a pre-initialized DB to /tmp and sets
    # BUSINESSNEWS_SKIP_INIT=1 — skipping seed/backfill keeps cold starts lean.
    # Turso mode also skips init: the hosted DB is already seeded/migrated.
    if os.environ.get("BUSINESSNEWS_SKIP_INIT") != "1" and not os.environ.get("BUSINESSNEWS_DB", "").strip().lower() == "turso":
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
    title="Wordds API",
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


CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' https: data:; "
    "connect-src 'self' https:; "
    "frame-ancestors 'self'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "object-src 'none'"
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Baseline security headers on every response; CSP on the HTML shell."""
    response = await call_next(request)
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    content_type = response.headers.get("content-type", "")
    if "text/html" in content_type or request.url.path in ("/", "/app"):
        response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
    return response


@app.middleware("http")
async def require_admin_token(request: Request, call_next):
    """Write/moderation endpoints need X-Admin-Token == $ADMIN_TOKEN.

    The deployed site is public: without this, anyone could add RSS
    sources, trigger ingests, or approve/reject moderated stories.
    Fail-closed: when ADMIN_TOKEN is unset every protected route is 401
    (the public frontend only uses GETs, so readers are unaffected).
    """
    path = request.url.path
    # Batch 2: reader reports + public notes are intentional public writes
    # (sanitized + rate-limited in routers/reports.py). Owner reads
    # (GET /reports, /owner/*) stay admin-gated even though they are GETs.
    public_write = request.method == "POST" and (
        path == "/reports" or re.fullmatch(r"/stories/\d+/notes", path)
    )
    protected = (
        request.method not in ("GET", "HEAD", "OPTIONS")
        or path.startswith("/moderation")
        or path == "/stats"
        or path.startswith("/owner")
        or (path == "/reports" and request.method == "GET")
    )
    if public_write:
        protected = False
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
    if path.endswith("/connections"):
        cache_control = "public, max-age=300, s-maxage=600, stale-while-revalidate=86400"
    elif path in ("/categories", "/industries", "/sources"):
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


@app.middleware("http")
async def best_effort_write_rate_limit(request: Request, call_next):
    """Bound bursts of non-ingestion POSTs per process; public reads never count.

    This in-memory guard is deliberately best-effort on serverless instances.
    RSS ingestion and health checks are exempt so this control cannot throttle
    scheduled ingestion or routine reader traffic.
    """
    if request.method != "POST" or request.url.path in RATE_LIMIT_EXEMPT_PATHS:
        return await call_next(request)

    client_key = request.client.host if request.client else "unknown"
    now = time.monotonic()
    buckets = getattr(app.state, "rate_limit_buckets", None)
    if buckets is None:
        buckets = {}
        app.state.rate_limit_buckets = buckets

    bucket = buckets.get(client_key)
    if bucket is None:
        if len(buckets) >= RATE_LIMIT_MAX_CLIENTS:
            expired = [
                key for key, value in buckets.items()
                if now - value[0] >= RATE_LIMIT_WINDOW_SECONDS
            ]
            for key in expired:
                buckets.pop(key, None)
        # Fail open rather than growing memory without bound or blocking a
        # legitimate caller when the small per-instance table is full.
        if len(buckets) >= RATE_LIMIT_MAX_CLIENTS:
            return await call_next(request)
        bucket = [now, 0]
        buckets[client_key] = bucket
    elif now - bucket[0] >= RATE_LIMIT_WINDOW_SECONDS:
        bucket[0], bucket[1] = now, 0

    if bucket[1] >= RATE_LIMIT_MAX_POSTS:
        return JSONResponse(
            {"detail": "Too many write requests. Please retry shortly."},
            status_code=429,
            headers={"Retry-After": str(RATE_LIMIT_WINDOW_SECONDS)},
        )
    bucket[1] += 1
    return await call_next(request)


@app.middleware("http")
async def log_request_json(request: Request, call_next):
    """Log minimal JSON request metadata; never inspect headers or bodies."""
    started = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        request_logger.info(
            "http_request",
            extra={
                "request_event": {
                    "event": "http_request",
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                }
            },
        )


if FRONTEND_DIR.exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIR)), name="frontend-assets")

app.include_router(system.router)
app.include_router(stories.router)
app.include_router(reports.router)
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
