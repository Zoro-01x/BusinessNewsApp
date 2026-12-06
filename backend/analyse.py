"""Evidence-grounded nine-dot analysis for BusinessNewsApp stories."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(__file__))

from config import get_section
from database import db_connection
from ingestion import ensure_story_content

ANALYSIS_VERSION = 1
PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "nine_dot.md"

DOT_TITLES = (
    "Core event",
    "Evidence and actors",
    "Business and economic mechanics",
    "Market and financial implications",
    "Customer and competitive implications",
    "Operational and supply-chain implications",
    "Policy and regulatory implications",
    "Risks, unknowns, and counter-evidence",
    "Next signals and watchpoints",
)

DOT_KEYWORDS = (
    ("announced", "reported", "plans", "launched", "agreed", "will"),
    ("said", "according", "company", "government", "authority", "executive"),
    ("revenue", "cost", "customer", "business", "capital", "demand", "operations"),
    ("market", "stock", "share", "investor", "funding", "loan", "valuation"),
    ("customer", "competitor", "adoption", "distribution", "brand", "consumer"),
    ("factory", "plant", "supply", "logistics", "capacity", "production", "delivery"),
    ("policy", "law", "regulator", "regulation", "tax", "government", "court"),
    ("risk", "uncertain", "could", "may", "warning", "challenge", "concern"),
    ("watch", "next", "expected", "planned", "will", "deadline", "review"),
)

_URL_RE = re.compile(r"https?://[^\s<>\"'\]\)]+", re.IGNORECASE)
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])\d+(?:[.,]\d+)*(?![A-Za-z0-9_])")


class AnalysisError(Exception):
    """Raised when a valid nine-dot analysis cannot be produced."""


class StoryNotFoundError(AnalysisError):
    """Raised when the requested story does not exist."""


def load_prompt() -> str:
    """Load the versioned nine-dot prompt."""
    try:
        return PROMPT_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise AnalysisError(f"Unable to load nine-dot prompt: {exc}") from exc


def _safe_article_value(value: str) -> str:
    """Keep untrusted article text inside its XML-like wrapper."""
    return (value or "").replace("<", "(").replace(">", ")").replace("</article_data>", "")


def _render_prompt(template: str, context: Dict[str, Any]) -> str:
    """Render the prompt with one article's source data."""
    rendered = template
    replacements = {
        "{{HEADLINE}}": context["headline"],
        "{{SOURCE_NAME}}": context["source_name"],
        "{{SOURCE_URL}}": context["source_url"],
        "{{ARTICLE_TEXT}}": context["article_text"],
    }
    for placeholder, val in replacements.items():
        rendered = rendered.replace(placeholder, _safe_article_value(str(val or "")))
    return rendered


def _split_sentences(text: str) -> List[str]:
    """Split source text into usable sentences without adding information."""
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if not cleaned:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", cleaned)
    return [p.strip() for p in parts if len(p.strip()) >= 15]


def _mock_prompt_response(context: Dict[str, Any]) -> str:
    """Build an evidence-grounded response when no local model is configured."""
    sentences = _split_sentences(context["article_text"])
    used = set()
    insights: List[str] = []

    for index, title in enumerate(DOT_TITLES):
        keywords = DOT_KEYWORDS[index]
        best_index: Optional[int] = None
        best_score = -1

        for sentence_index, sentence in enumerate(sentences):
            if sentence_index in used:
                continue
            lower = sentence.lower()
            score = sum(1 for keyword in keywords if keyword in lower)
            if score > best_score:
                best_score = score
                best_index = sentence_index

        if best_index is None:
            insights.append(f"No signal — {title.lower()} is not established by the source.")
        else:
            used.add(best_index)
            sentence = sentences[best_index]
            insights.append(f"{title}: {sentence}")

    source_url = context["source_url"]
    response = {
        "dots": [
            {
                "order": index + 1,
                "title": DOT_TITLES[index],
                "insight": insights[index],
                "citation": source_url,
            }
            for index in range(9)
        ],
        "strategic_lens": (
            "Use a cautious strategic lens: act on the reported facts, distinguish "
            "implications from evidence, and treat unsupported signals as No signal."
        ),
        "sources": [source_url],
    }
    return json.dumps(response, ensure_ascii=False)


def _run_local_model(prompt: str) -> Optional[str]:
    """Run the prompt through llama.cpp when configured via env or config.yaml."""
    summ_cfg = get_section("summarization")
    model_path = (
        os.environ.get("BUSINESSNEWS_LLAMA_MODEL", "").strip()
        or (str(summ_cfg.get("model_path") or "").strip() if summ_cfg.get("provider") == "llama.cpp" else "")
    )
    if not model_path:
        return None

    llm_binary = (
        os.environ.get("BUSINESSNEWS_LLAMA_BINARY", "").strip()
        or str(summ_cfg.get("llm_binary") or "llama-cli").strip()
    )
    try:
        result = subprocess.run(
            [
                llm_binary,
                "-m", model_path,
                "-p", prompt,
                "-n", "1800",
                "--temp", "0.2",
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    if result.returncode != 0:
        return None
    output = result.stdout.strip()
    return output or None


def run_prompt(prompt: str, context: Dict[str, Any]) -> str:
    """Run the nine-dot prompt and return raw model output."""
    return _run_local_model(prompt) or _mock_prompt_response(context)


def _extract_json_object(raw_output: str) -> Dict[str, Any]:
    """Extract and decode the JSON object from a model response."""
    if not isinstance(raw_output, str) or not raw_output.strip():
        raise AnalysisError("Analysis model returned no output")
    start = raw_output.find("{")
    end = raw_output.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise AnalysisError("Analysis model did not return a JSON object")
    try:
        parsed = json.loads(raw_output[start : end + 1])
    except json.JSONDecodeError as exc:
        raise AnalysisError(f"Analysis model returned invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise AnalysisError("Analysis output must be a JSON object")
    return parsed


def _numeric_tokens(text: str) -> set:
    """Extract numeric tokens while ignoring punctuation-only differences."""
    return {tok.replace(",", "") for tok in _NUMBER_RE.findall(text or "")}


def _validate_output(payload: Dict[str, Any], context: Dict[str, Any]) -> tuple:
    """Validate exact dot count, citations, links, and numeric provenance."""
    dots = payload.get("dots")
    if not isinstance(dots, list) or len(dots) != 9:
        raise AnalysisError("Nine-dot analysis must contain exactly nine dots")

    source_url = context["source_url"]
    normalized_dots: List[Dict[str, Any]] = []
    insight_texts: List[str] = []

    for index, dot in enumerate(dots):
        if not isinstance(dot, dict):
            raise AnalysisError(f"Dot {index + 1} must be an object")
        if dot.get("order") != index + 1:
            raise AnalysisError(f"Dot {index + 1} is out of order")
        title = dot.get("title")
        insight = dot.get("insight")
        citation = dot.get("citation")

        if not isinstance(title, str) or not title.strip():
            raise AnalysisError(f"Dot {index + 1} must have a non-empty title")
        if not isinstance(insight, str) or not insight.strip():
            raise AnalysisError(f"Dot {index + 1} must have a non-empty insight")
        if not isinstance(citation, str) or citation.strip() != source_url:
            raise AnalysisError(f"Dot {index + 1} must cite the supplied source URL")

        normalized_dots.append(
            {
                "order": index + 1,
                "title": title.strip(),
                "insight": insight.strip(),
                "citation": source_url,
            }
        )
        insight_texts.append(insight.strip())

    strategic_lens = payload.get("strategic_lens")
    if not isinstance(strategic_lens, str) or not strategic_lens.strip():
        raise AnalysisError("Nine-dot analysis must include a non-empty strategic lens")
    strategic_lens = strategic_lens.strip()

    sources = payload.get("sources")
    if not isinstance(sources, list) or sources != [source_url]:
        raise AnalysisError("Nine-dot analysis may cite only the supplied source URL")

    link_text = " ".join(insight_texts + [strategic_lens])
    for link in _URL_RE.findall(link_text):
        if link.rstrip(".,;:!?") != source_url:
            raise AnalysisError("Nine-dot analysis contains an unverified link")

    source_evidence = " ".join(
        (
            context["headline"],
            context["source_name"],
            context["source_url"],
            context["article_text"],
        )
    )
    allowed_numbers = _numeric_tokens(source_evidence)
    for text in insight_texts + [strategic_lens]:
        unsupported = _numeric_tokens(text) - allowed_numbers
        if unsupported:
            raise AnalysisError(
                "Nine-dot analysis contains a number not present in the source: "
                + ", ".join(sorted(unsupported))
            )

    return normalized_dots, strategic_lens, [source_url]


def analyse_story(story_id: int) -> Dict[str, Any]:
    """Generate, validate, and save a nine-dot analysis for one story."""
    with db_connection() as conn:
        row = conn.execute(
            "SELECT id, headline, source_url, source_name, content FROM stories WHERE id = ?",
            (story_id,),
        ).fetchone()

    if not row:
        raise StoryNotFoundError(f"Story {story_id} not found")

    article_text = (row["content"] or "").strip()
    if not article_text:
        article_text = ensure_story_content(story_id).strip()
    if not article_text:
        raise AnalysisError(f"Story {story_id} has no full article text available for analysis")

    context = {
        "headline": row["headline"] or "",
        "source_url": row["source_url"] or "",
        "source_name": row["source_name"] or "",
        "article_text": article_text[:5000],
    }

    prompt = _render_prompt(load_prompt(), context)
    raw_output = run_prompt(prompt, context)
    dots, strategic_lens, sources = _validate_output(_extract_json_object(raw_output), context)

    with db_connection() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            version_row = conn.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 AS next_version "
                "FROM analyses WHERE story_id = ? AND (story_ids IS NULL OR story_ids = '[]')",
                (story_id,),
            ).fetchone()
            version = version_row["next_version"]
            cursor = conn.execute(
                "INSERT INTO analyses (story_id, story_ids, dots_json, strategic_lens, sources_json, version) "
                "VALUES (?, '[]', ?, ?, ?, ?)",
                (
                    story_id,
                    json.dumps(dots, ensure_ascii=False),
                    strategic_lens,
                    json.dumps(sources, ensure_ascii=False),
                    version,
                ),
            )
            analysis_id = cursor.lastrowid
            created_at_row = conn.execute(
                "SELECT created_at FROM analyses WHERE id = ?",
                (analysis_id,),
            ).fetchone()
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    return {
        "analysis_id": analysis_id,
        "story_id": story_id,
        "dots": dots,
        "strategic_lens": strategic_lens,
        "sources": sources,
        "created_at": created_at_row["created_at"],
        "version": version,
    }
