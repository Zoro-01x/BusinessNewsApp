"""Offline PR57 quality check for cached REAL provider responses; never calls a model."""
import argparse
import json
import re
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from llm_summarization import validate_llm_summary
from reel_patterns import validate_factual_claims, validate_hook

KNOWN_FACT_FAILURES = {
    23932: "comparison_scope_mismatch:additions_not_totals",
    23919: "contradicted_number:deposits:2!=2.86",
    23873: "causal_claim_exceeds_source_modality",
}


def _sentences(text):
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+", str(text or "")) if part.strip()]


def evidence_quotes(summary, source_text):
    source_sentences = _sentences(source_text)
    normalized_source = str(source_text or "").replace(",", "")
    evidence = []
    numbers = re.findall(r"(?<![A-Za-z0-9])(?:[$₹€£]\s*)?\d[\d,]*(?:\.\d+)?", str(summary or ""))
    for number in numbers:
        token = re.sub(r"[^0-9.]", "", number).replace(",", "")
        if not token:
            continue
        pattern = re.compile(r"(?<![0-9.])" + re.escape(token) + r"(?![0-9.])")
        if pattern.search(normalized_source):
            sentence = next((item for item in source_sentences if token in item.replace(",", "")), "")
            evidence.append(f"{number}: “{sentence[:260]}”" if sentence else f"{number}: source match found")
        else:
            evidence.append(f"{number}: NOT FOUND in source excerpt")
    comparison_terms = ("more than", "more homes", "more homeowners", "record", "highest", "lowest", "higher than", "lower than", "compared with", "versus", "vs")
    causal_terms = ("because", "due to", "driven by", "caused", "forces", "forced", "leads to", "could", "may", "might")
    summary_lower = str(summary or "").casefold()
    for label, terms in (("comparison", comparison_terms), ("causal/modality", causal_terms)):
        if any(term in summary_lower for term in terms):
            matched = [sentence for sentence in source_sentences if any(term in sentence.casefold() for term in terms)]
            evidence.append(f"{label}: “{matched[0][:260]}”" if matched else f"{label}: no matching sentence in source excerpt")
    return " | ".join(evidence) or "No numeric/comparison/causal claim evidence extracted."


def classify_fact_review(story_id, summary, source_text, source_is_complete):
    known = KNOWN_FACT_FAILURES.get(int(story_id or 0))
    if known:
        return "FAIL:" + known
    if not source_text:
        return "UNVERIFIED_NO_SOURCE_TEXT"
    ok, reason = validate_factual_claims(summary, source_text)
    if ok:
        return "PASS_SOURCE_TEXT" if source_is_complete else "PASS_SOURCE_EXCERPT_ONLY"
    if source_is_complete or reason.startswith((
        "contradicted_number:", "comparison_scope_mismatch:",
        "causal_claim_exceeds_source_modality",
        "assertive_forecast_exceeds_source_modality",
    )):
        return "FAIL:" + reason
    return "UNVERIFIED_INCOMPLETE_SOURCE:" + reason


def classify_hook_review(hook, title, source_text, source_is_complete):
    if not source_text:
        return "UNVERIFIED_NO_SOURCE_TEXT", "source_text_missing"
    ok, reason = validate_hook(hook, title, source_text)
    if ok:
        return "ACCEPTED", reason
    if not source_is_complete and reason.startswith(("unsupported_number:", "unsupported_name:", "unsupported_comparison")):
        return "UNVERIFIED_INCOMPLETE_SOURCE", reason
    return "REJECTED", reason


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="Path to cached live LLM artifact JSON")
    args = parser.parse_args()
    rows = json.loads(Path(args.input).read_text(encoding="utf-8"))
    eligible = [row for row in rows if row.get("feed_eligibility")]
    output = [
        "# PR57 offline cached-output review",
        "",
        "OFFLINE: no provider calls. Factual checks use source_text_excerpt/source_text_fetched only; manual editorial summaries are never used as evidence.",
        "",
        "| ID | Story | Words | Structure | Factual review | Source evidence quotes | Raw hook | Hook review | Exact hook reason |",
        "|---:|---|---:|---|---|---|---|---|---|",
    ]
    structural = hooks = confirmed = unverified = 0
    for row in rows:
        if not row.get("feed_eligibility"):
            output.append(
                f'| {row.get("id")} | {row.get("title", "")} | — | EXCLUDED | — | — | — | EXCLUDED | {row.get("feed_exclusion_reason", "")} |'
            )
            continue
        story_id = row.get("id")
        title = row.get("title", "")
        summary = row.get("actual_summary", "")
        hook = row.get("actual_hook", "")
        source_text = row.get("source_text_excerpt") or row.get("source_text_fetched") or ""
        source_is_complete = bool(row.get("source_text_is_complete") or row.get("source_text_fetched"))
        structure_ok = bool(validate_llm_summary(summary, title))
        structural += int(structure_ok)
        fact_status = classify_fact_review(story_id, summary, source_text, source_is_complete)
        confirmed += int(fact_status.startswith("FAIL:"))
        unverified += int(fact_status.startswith("UNVERIFIED"))
        hook_status, hook_reason = classify_hook_review(hook, title, source_text, source_is_complete)
        hooks += int(hook_status == "ACCEPTED")
        clean = lambda value: str(value or "").replace("|", "\\|").replace("\n", " ").strip()
        quote_text = evidence_quotes(summary, source_text)
        output.append(
            "| " + " | ".join(clean(value) for value in (
                story_id, title, len(summary.split()) if summary else "—",
                "PASS" if structure_ok else "FAIL",
                fact_status, quote_text, hook, hook_status, hook_reason,
            )) + " |"
        )
    output.extend([
        "",
        f"- Eligible model responses: {len(eligible)}/17",
        f"- Summary structure (40–65 words, four sentences): {structural}/{len(eligible)}",
        f"- Hooks accepted with source text available: {hooks}/{len(eligible)}",
        f"- Confirmed factual failures (including locked original failures): {confirmed}",
        f"- Rows unverified for missing/incomplete source text: {unverified}",
        "- A source-excerpt pass means the checked claims are present in the excerpt; it is not a claim that omitted article text was audited.",
    ])
    print("\n".join(output))


if __name__ == "__main__":
    main()
