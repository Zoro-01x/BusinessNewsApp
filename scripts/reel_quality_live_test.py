"""Controlled, read-only live LLM comparison for the 20-story editorial corpus."""
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from editorial_quality import classify_business_feed
from llm_summarization import PROVIDERS, SummaryRunBudget, fetch_article_text

DOC = ROOT / "docs" / "reel-pattern-validation.md"
OUT = ROOT / "artifacts" / "reel-quality-live-results.json"
MIN_SOURCE_WORDS = 120


def load_corpus():
    rows = []
    for line in DOC.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        parts = [part.strip() for part in line.strip().strip("|").split("|")]
        if len(parts) < 6 or not re.match(r"^\d+\s*/", parts[0]):
            continue
        match = re.search(r"\[([^\]]+)\]\((https?://[^)]+)\)", parts[1])
        if not match:
            raise RuntimeError(f"Missing source URL for corpus row {parts[0]}")
        rows.append({
            "id": int(parts[0].split("/")[0].strip()),
            "source": parts[0].split("/", 1)[1].strip(),
            "title": match.group(1),
            "url": match.group(2),
            "manual_pattern": parts[2],
            "manual_hook": parts[3],
            "manual_summary": parts[4],
        })
    if len(rows) != 20:
        raise RuntimeError(f"Expected exactly 20 source records, found {len(rows)}")
    return rows


def main():
    provider_env = {
        key: os.environ.get(key, "").strip()
        for key in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "GROQ_API_KEY", "OPENROUTER_API_KEY")
    }
    configured = {
        "cloudflare": bool(provider_env["CLOUDFLARE_API_TOKEN"] and provider_env["CLOUDFLARE_ACCOUNT_ID"]),
        "groq": bool(provider_env["GROQ_API_KEY"]),
        "openrouter": bool(provider_env["OPENROUTER_API_KEY"]),
    }
    if not any(configured.values()):
        print("BLOCKED: no supported provider credentials are configured; no model requests were made.")
        return 2

    corpus = load_corpus()
    results = []
    for index, story in enumerate(corpus):
        eligibility = classify_business_feed(story["title"], "", story["url"])
        result = {
            **story,
            "feed_eligibility": eligibility["eligible"],
            "feed_exclusion_reason": None if eligibility["eligible"] else eligibility["reason"],
            "provider": "not_run",
            "model": "",
        }
        try:
            if not eligibility["eligible"]:
                # Excluded items are deliberately not fetched or sent to the pattern model.
                result["status"] = "excluded_before_pattern"
                result["actual_pattern"] = ""
                result["actual_hook"] = ""
                result["actual_summary"] = ""
                results.append(result)
                print(json.dumps({"id": result["id"], "status": result["status"],
                                  "feed_exclusion_reason": result["feed_exclusion_reason"]}, ensure_ascii=False))
                continue
            article = fetch_article_text(story["url"])
            words = len(article.split())
            result["source_words_fetched"] = words
            if words < MIN_SOURCE_WORDS:
                result["status"] = "source_unavailable_or_too_short"
                result["actual_pattern"] = ""
                result["actual_hook"] = ""
                result["actual_summary"] = ""
            else:
                if index:
                    time.sleep(6)
                budget = SummaryRunBudget(env=provider_env, sleeper=time.sleep)
                summary, metadata = budget.summarize(
                    story["title"], article, story["source"], story["url"]
                )
                provider_used = budget.last_raw_provider
                raw_output = budget.last_raw_output
                raw_payload = {}
                if isinstance(raw_output, str):
                    cleaned = raw_output.strip()
                    cleaned = re.sub(r"^\\s*```(?:json)?\\s*|\\s*```$", "", cleaned, flags=re.I)
                    try:
                        raw_payload = json.loads(cleaned)
                    except (TypeError, ValueError):
                        raw_payload = {}
                actual_model_output = bool(provider_used and raw_output)
                result["actual_pattern"] = raw_payload.get("pattern", metadata.get("pattern", "plain_update"))
                result["actual_hook"] = raw_payload.get("hook_headline", metadata.get("hook_headline", ""))
                result["actual_summary"] = raw_payload.get("summary_60") or raw_payload.get("summary") or ""
                result["actual_raw_response"] = raw_output if actual_model_output else ""
                result["validation_status"] = "accepted_by_app" if budget.llm_ok > 0 else ("rejected_by_app_validator" if actual_model_output else "no_model_response")
                result["model"] = budget.last_raw_model or metadata.get("model_name", "")
                result["provider"] = provider_used or "unknown"
                result["status"] = "model_output" if actual_model_output else "provider_fallback_or_error"
                result["llm_attempted"] = budget.llm_attempted
                result["llm_ok"] = budget.llm_ok
                result["llm_retry"] = budget.llm_retry
                result["provider_configured"] = {
                    provider["name"]: budget._provider_configured(provider) for provider in PROVIDERS
                }
                result["provider_ok"] = dict(budget.provider_ok)
                result["provider_errors"] = dict(budget.provider_errors)
        except Exception as exc:
            result["status"] = "error"
            result["error"] = type(exc).__name__
            result["actual_pattern"] = ""
            result["actual_hook"] = ""
            result["actual_summary"] = ""
        results.append(result)
        print(json.dumps({
            "id": result["id"], "status": result["status"],
            "provider": result.get("provider"), "source_words_fetched": result.get("source_words_fetched"),
            "pattern": result.get("actual_pattern"),
        }, ensure_ascii=False))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    def md(value):
        return str(value or "").replace("|", "\\|").replace("\n", " ").strip()
    table = [
        "# PR #57 live LLM comparison — actual model outputs only",
        "",
        "Manual columns are the editorial baseline. Actual columns are populated only when a configured provider returned a model response; extractive fallback is never copied into actual fields.",
        "",
        "| ID | Original headline | Feed decision | Manual pattern | Manual hook | Manual summary | Actual pattern | Actual hook | Actual summary | Validation / provider |",
        "|---:|---|---|---|---|---|---|---|---|---|",
    ]
    for item in results:
        decision = "Eligible" if item["feed_eligibility"] else "Excluded: " + str(item["feed_exclusion_reason"])
        table.append("| " + " | ".join(md(v) for v in (
            item["id"], item.get("title"), decision, item.get("manual_pattern"), item.get("manual_hook"),
            item.get("manual_summary"), item.get("actual_pattern"), item.get("actual_hook"),
            item.get("actual_summary"), item.get("validation_status", item.get("status")) + " / " + str(item.get("provider") or ""),
        )) + " |")
    OUT.with_suffix(".md").write_text("\n".join(table) + "\n", encoding="utf-8")
    successes = sum(item["status"] == "model_output" for item in results)
    excluded = sum(item["status"] == "excluded_before_pattern" for item in results)
    expected = sum(1 for item in results if item["feed_eligibility"])
    print(f"RESULT: {successes}/{expected} eligible stories produced actual model output; {excluded}/20 excluded before pattern; report={OUT} and {OUT.with_suffix('.md')}")
    return 0 if successes == expected and excluded == 20 - expected else 1


if __name__ == "__main__":
    raise SystemExit(main())
