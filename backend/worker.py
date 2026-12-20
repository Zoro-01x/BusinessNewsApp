"""Cloudflare Python Worker entrypoint for the independent preview API."""

import os

from workers import WorkerEntrypoint, asgi


class Default(WorkerEntrypoint):
    """Serve the existing FastAPI application and run scheduled ingestion."""

    def __init__(self, ctx, env):
        super().__init__(ctx, env)
        # The Worker entrypoint directory is the Python import root. Copy the
        # supported Cloudflare bindings before importing backend modules,
        # because database.py reads configuration at import time.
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

        # Import only the API during cold start. The poller pulls in thread-pool
        # modules that Workers do not support and are not needed for fetches.
        from main import app

        self.app = app

    async def fetch(self, request):
        return await asgi.fetch(self.app, request, self.env)

    async def scheduled(self, controller, env, ctx):
        # Import the scheduled work only when a cron invocation actually runs.
        # Python threads remain disabled; feed requests run sequentially.
        from poller import poll_once

        poll_once(concurrent_fetch=False)
