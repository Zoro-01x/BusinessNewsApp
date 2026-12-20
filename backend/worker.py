"""Cloudflare Python Worker entrypoint for the independent preview API."""

import os

from workers import WorkerEntrypoint, asgi


class Default(WorkerEntrypoint):
    """Serve the existing FastAPI application and run scheduled ingestion."""

    def __init__(self, ctx, env):
        super().__init__(ctx, env)
        # The existing backend reads its configuration through os.environ.
        # Copy only the explicitly supported Cloudflare bindings before
        # importing backend modules (database.py reads them at import time).
        for key in (
            "BUSINESSNEWS_DB",
            "BUSINESSNEWS_SKIP_INIT",
            "BUSINESSNEWS_DISABLE_POLLER",
            "TURSO_URL",
            "TURSO_TOKEN",
            "ADMIN_TOKEN",
        ):
            value = getattr(env, key, None)
            if value is not None:
                os.environ[key] = str(value)

        from backend.main import app
        from backend.poller import poll_once

        self.app = app
        self.poll_once = poll_once

    async def fetch(self, request):
        return await asgi.fetch(self.app, request, self.env)

    async def scheduled(self, controller, env, ctx):
        # No Python thread pool in Workers. Keep feed requests sequential;
        # summary generation is part of ingestion and maintenance retries.
        self.poll_once(concurrent_fetch=False)
