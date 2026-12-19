"""Long-running ingestion worker for an always-on container service.

Run as a separate process from the Vercel API. The worker uses the same
Turso credentials and poller implementation as the manual ingestion job.
"""
from __future__ import annotations

import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from poller import poll_interval_seconds, poll_once  # noqa: E402

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("businessnews.worker")
stop = threading.Event()


def _request_stop(signum, _frame):
    logger.info("received signal %s; stopping after current cycle", signum)
    stop.set()


def main() -> int:
    if os.getenv("BUSINESSNEWS_DB", "").strip().lower() != "turso":
        logger.error("BUSINESSNEWS_DB=turso is required for the production worker")
        return 2
    if not os.getenv("TURSO_URL") or not os.getenv("TURSO_TOKEN"):
        logger.error("TURSO_URL and TURSO_TOKEN are required")
        return 2

    signal.signal(signal.SIGTERM, _request_stop)
    signal.signal(signal.SIGINT, _request_stop)
    interval = max(60, poll_interval_seconds())
    logger.info("worker started; target interval=%ss", interval)

    while not stop.is_set():
        started = time.monotonic()
        try:
            poll_once(run_maintenance=False)
        except Exception:
            logger.exception("ingestion cycle failed")
        elapsed = time.monotonic() - started
        stop.wait(max(0, interval - elapsed))

    logger.info("worker stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
