"""Restore moderation states changed by reclassify_legacy_nonbusiness.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from database import db_connection
from reclassify_legacy_nonbusiness import rollback_reclassification


def main():
    with db_connection() as conn:
        result = rollback_reclassification(conn)
    print("LEGACY_RELEVANCE_ROLLBACK " + str(result))


if __name__ == "__main__":
    main()
