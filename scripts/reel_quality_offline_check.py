"""Offline PR57 quality check for cached REAL provider responses; never calls a model."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from llm_summarization import validate_llm_summary
from reel_patterns import validate_factual_claims, validate_hook


CONFIRMED_FACT_REASONS = (
    "contradicted_number:",
    "comparison_scope_mismatch:",
    "causal_claim_not_stated_at_that_strength",
)


def classify_fact_review(summary, title, source_text, source_is_complete):
    ok, reason = validate_factual_claims(summary, " ".join((title, source_text)))
    if ok:
        return "PASS" if source_is_complete else "PASS_AGAINST_STORED_SUMMARY"
    if source_is_complete or reason.startswith(CONFIRMED_FACT_REASONS):
        return "FAIL:" + reason
    return "UNVERIFIED_SOURCE_EXCERPT:" + reason


def classify_hook_review(hook, title, source_text, source_is_complete):
    ok, reason = validate_hook(hook, title, source_text)
    if ok:
        return "ACCEPTED", reason
    if not source_is_complete and reason.startswith(("unsupported_number:", "unsupported_name:", "unsupported_comparison")):
        return "UNVERIFIED_SOURCE_EXCERPT", reason
    return "REJECTED", reason


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="Path to the downloaded live LLM artifact JSON")
    args = parser.parse_args()
    rows = json.loads(Path(args.input).read_text(encoding="utf-8"))
    eligible = [row for row in rows if row.get("feed_eligibility")]
    output = [
        "# PR57 offline cached-output review",
        "",
        "OFFLINE: this script reads cached REAL provider output only. It makes no provider or network requests and never rewrites model output.",
        "",
        "| ID | Story | Words | Summary structure | Factual review | Raw hook | Hook review | Exact hook reason |",
        "|---:|---|---:|---|---|---|---|---|",
    ]
    structural = 0
    hooks = 0
    confirmed = 0
    unverified = 0
    for row in rows:
        if not row.get("feed_eligibility"):
            output.append(
                f'| {row.get("id")} | {row.get("title", "")} | — | EXCLUDED | — | — | EXCLUDED | {row.get("feed_exclusion_reason", "")} |'
            )
            continue
        title = row.get("title", "")
        summary = row.get("actual_summary", "")
        hook = row.get("actual_hook", "")
        source_text = row.get("source_text_fetched") or row.get("manual_summary") or ""
        source_is_complete = bool(row.get("source_text_fetched"))
        structure_ok = bool(validate_llm_summary(summary, title))
        structural += int(structure_ok)
        fact_status = classify_fact_review(summary, title, source_text, source_is_complete)
        confirmed += int(fact_status.startswith("FAIL:"))
        unverified += int(fact_status.startswith("UNVERIFIED_SOURCE_EXCERPT:"))
        hook_status, hook_reason = classify_hook_review(hook, title, source_text, source_is_complete)
        hooks += int(hook_status == "ACCEPTED")
        words = len(summary.split())
        clean = lambda value: str(value or "").replace("|", "\\|").replace("\n", " ").strip()
        output.append(
            "| " + " | ".join(clean(value) for value in (
                row.get("id"), title, words,
                "PASS" if structure_ok else "FAIL",
                fact_status, hook, hook_status, hook_reason,
            )) + " |"
        )
    output.extend([
        "",
        f"- Eligible model responses: {len(eligible)}/17",
        f"- Summary structure (40–65 words, four sentences): {structural}/{len(eligible)}",
        f"- Hooks accepted by source-aware checks: {hooks}/{len(eligible)}",
        f"- Confirmed factual failures in cached source evidence: {confirmed}",
        f"- Factual rows requiring full source text: {unverified}",
        "- Missing full source text is reported as UNVERIFIED, never treated as proof of an error or proof of correctness.",
    ])
    print("\n".join(output))


if __name__ == "__main__":
    main()
