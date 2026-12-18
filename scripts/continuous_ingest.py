"""Continuous ingestion worker for Render background-worker service.

The web process never starts ingestion in production. This dedicated process runs
one complete ingestion pass, then waits a short interval before checking sources
again. Stories become visible to connected readers through the API's SSE stream.
"""
import logging
import os
import signal
import time

from cloud_ingest import main as ingest_once

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("businessnewsapp.continuous_ingest")
STOP = False


def _stop(_signum, _frame):
    global STOP
    STOP = True


def main():
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    interval = max(15, int(os.environ.get("NEWS_INGEST_INTERVAL_SECONDS", "30")))
    logger.info("continuous ingestion worker started; interval=%ss", interval)
    while not STOP:
        started = time.monotonic()
        try:
            result = ingest_once()
            if result:
                logger.warning("ingestion pass returned status=%s", result)
        except Exception:
            logger.exception("ingestion pass failed; worker will retry")
        elapsed = time.monotonic() - started
        wait_for = max(1, interval - elapsed)
        logger.info("ingestion pass took %.1fs; next pass in %.1fs", elapsed, wait_for)
        deadline = time.monotonic() + wait_for
        while not STOP and time.monotonic() < deadline:
            time.sleep(min(1, deadline - time.monotonic()))
    logger.info("continuous ingestion worker stopped")


if __name__ == "__main__":
    main()
