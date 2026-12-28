"""Daily, explicitly separated taxonomy and retention maintenance."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from database import USE_TURSO, backfill_rss_taxonomy, db_connection, init_app_db
from ingestion import prune_old_stories
from config import get_section
from llm_summarization import SummaryRunBudget
from summarization import upsert_story_summary


def upgrade_extractive_summaries(limit: int = 15) -> dict:
    """Upgrade older extractive summaries with the optional bounded LLM chain."""
    budget = SummaryRunBudget()
    with db_connection() as conn:
        rows = conn.execute(
            "SELECT s.id, s.headline, s.content, s.source_url, s.source_name "
            "FROM stories s JOIN article_summaries a ON a.story_id = s.id "
            "WHERE a.id = (SELECT MAX(a2.id) FROM article_summaries a2 WHERE a2.story_id = s.id) "
            "AND a.model_name = 'extractive-summarizer-v3' "
            "ORDER BY s.published_at DESC, s.id DESC LIMIT ?",
            (min(15, max(0, int(limit))),),
        ).fetchall()
    selected = len(rows)
    upgraded = 0
    for row in rows:
        summary, metadata = budget.summarize(
            row["headline"] or "", row["content"] or "",
            row["source_name"] or "", row["source_url"] or "",
        )
        if metadata["provider"] == "extractive" or not summary:
            continue
        class SummaryModel:
            model_name = metadata["model_name"]
            model_version = metadata["model_version"]
        with db_connection() as conn:
            upsert_story_summary(conn, row["id"], summary, SummaryModel())
            conn.commit()
        upgraded += 1
    return {"selected": selected, "upgraded": upgraded, "retained_extractive": max(0, selected - upgraded), **budget.metrics()}


def main(mode: str = "full") -> int:
    if mode not in {"full", "summaries-only"}:
        raise ValueError(f"Unsupported maintenance mode: {mode}")
    if not USE_TURSO:
        init_app_db()

    if mode == "summaries-only":
        summary_metrics = upgrade_extractive_summaries(limit=15)
        print(f"MAINTENANCE_METRICS mode=summaries-only selected={summary_metrics.get('selected', 0)} upgraded={summary_metrics.get('upgraded', 0)} retained_extractive={summary_metrics.get('retained_extractive', 0)} taxonomy_backfill=skipped prune=skipped")
        print("SUMMARY_MAINTENANCE_METRICS " + json.dumps(summary_metrics, sort_keys=True, separators=(",", ":")))
        return 0

    retention_days = max(1, int(get_section("ingestion").get("retention_days", 15)))
    with db_connection() as conn:
        backfill_rss_taxonomy(conn)
        pruned = prune_old_stories(conn, retention_days=retention_days)
        conn.commit()
    summary_metrics = upgrade_extractive_summaries(limit=15)
    print(f"MAINTENANCE_METRICS mode=full selected={summary_metrics.get('selected', 0)} upgraded={summary_metrics.get('upgraded', 0)} retained_extractive={summary_metrics.get('retained_extractive', 0)} taxonomy_backfill=completed pruned={pruned} retention_days={retention_days}")
    print("SUMMARY_MAINTENANCE_METRICS " + json.dumps(summary_metrics, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Wordds database maintenance")
    parser.add_argument("--mode", choices=("full", "summaries-only"), default="full")
    args = parser.parse_args()
    raise SystemExit(main(args.mode))
