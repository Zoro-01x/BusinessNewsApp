"""Render runtime configuration tests."""

import asyncio
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from main import app, lifespan  # noqa: E402


class RenderRuntimeTests(unittest.TestCase):
    def test_external_scheduler_disables_internal_poller(self):
        async def exercise_lifespan():
            with patch.dict(
                os.environ,
                {
                    "BUSINESSNEWS_DB": "turso",
                    "BUSINESSNEWS_DISABLE_POLLER": "1",
                },
            ):
                with patch("main.start_poller_thread") as start_poller:
                    async with lifespan(app):
                        pass
                    start_poller.assert_not_called()

        asyncio.run(exercise_lifespan())


if __name__ == "__main__":
    unittest.main()
