"""Fetch original article text for cached PR57 responses; never calls a model."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from llm_summarization import MAX_INPUT_WORDS, compress_article_input, fetch_article_text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="Original cached live-run JSON")
    parser.add_argument("--output", required=True, help="New JSON path; input is never overwritten")
    args = parser.parse_args()
    rows = json.loads(Path(args.input).read_text(encoding="utf-8"))
    fetched = failed = 0
    for row in rows:
        if not row.get("feed_eligibility"):
            continue
        source = fetch_article_text(row.get("url", ""))
        if not source:
            row["source_fetch_status"] = "unavailable"
            failed += 1
            continue
        excerpt, source_words = compress_article_input(source, row.get("title", ""))
        if not excerpt:
            row["source_fetch_status"] = "empty_after_extraction"
            failed += 1
            continue
        row["source_text_excerpt"] = excerpt
        row["source_text_is_complete"] = source_words <= MAX_INPUT_WORDS
        row["source_fetch_status"] = "fetched"
        row["source_words_backfilled"] = source_words
        fetched += 1
    Path(args.output).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Fetched {fetched}; unavailable/empty {failed}; total eligible {fetched + failed}.")
    print(f"Output: {args.output}")


if __name__ == "__main__":
    main()
