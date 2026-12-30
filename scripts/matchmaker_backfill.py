"""Run a one-shot, bounded Matchmaker backfill (maximum 50 stories)."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from matchmaker import backfill_matchmaker


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args()
    if args.limit < 0 or args.limit > 50:
        parser.error("--limit must be between 0 and 50")
    result = backfill_matchmaker(args.limit)
    print("MATCHMAKER_BACKFILL " + json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
