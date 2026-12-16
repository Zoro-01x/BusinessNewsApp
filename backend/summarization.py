"""AI Summarization Module for Business News App.

Supports:
1. Mock extractive summarizer (no local AI model needed)
2. llama.cpp local inference (production)
"""

import re
import subprocess
from typing import Any, Dict, List, Optional

SUMMARY_MAX_WORDS = 60

SUMMARY_PROMPT_TEMPLATE = """You are a business news analyst. Summarize the provided article in approximately 60 words. Focus on:
1. What happened?
2. Which companies, industries or markets are affected?
3. Why does this matter to business owners, investors or executives?
4. What could happen next, if supported by the article?

Rules:
- Use only information supported by the source.
- Do not invent financial figures or predictions.
- Maintain neutral, factual language.
- Avoid unnecessary background information.
- Clearly distinguish reported facts from implications.
- Output no more than 60 words.

Article:
{article_text}

Summary:"""


class MockSummarizer:
    """Extractive summarizer (no AI model needed)."""

    JUNK_MARKERS = [
        "to play this video", "enable javascript", "video can not be played",
        "share close panel", "copy page link", "close live coverage",
        "read more about", "subsection", "published 1", "published 2",
        "sign up for", "newsletter", "cookie", "advertisement",
        "all rights reserved", "related topics", "more on this story",
    ]

    BUSINESS_KEYWORDS = [
        "company", "business", "market", "invest", "stock", "share", "shares",
        "revenue", "profit", "ceo", "cfo", "industry", "economy", "trade",
        "finance", "corporate", "capital", "growth", "deal", "acquisition",
        "merger", "startup", "funding", "bank", "inflation", "gdp", "warn",
        "price", "cost", "sales", "earnings", "valuation", "regulator",
        "tariff", "jobs", "layoff", "economist", "analyst", "forecast",
    ]

    def __init__(self, max_words: int = SUMMARY_MAX_WORDS):
        self.model_name = "extractive-summarizer-v2"
        self.model_version = "0.2.0"
        self.max_words = max_words

    def _clean(self, text: str) -> str:
        """Strip HTML tags, entities and normalize whitespace."""
        if not text:
            return ""
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"&[a-z]+;|&#\d+;", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    def _is_junk(self, sentence: str) -> bool:
        s = sentence.lower()
        return any(marker in s for marker in self.JUNK_MARKERS)

    @staticmethod
    def _split_sentences(text: str) -> List[str]:
        parts = re.split(
            r"(?<!\bMr)(?<!\bMrs)(?<!\bMs)(?<!\bDr)(?<!\bSt)(?<!\bvs)(?<!\bInc)(?<!\bLtd)(?<!\bU\.S)(?<!\bNo)([.!?]+)\s+",
            text,
        )
        sentences = []
        for i in range(0, len(parts) - 1, 2):
            s = (parts[i] + parts[i + 1]).strip()
            if s:
                sentences.append(s)
        if parts:
            tail = parts[-1].strip()
            if tail and not re.match(r"^[.!?]+$", tail):
                sentences.append(tail)
        return [s for s in sentences if len(s.split()) >= 4]

    def _score(self, sentence: str, index: int, headline: str) -> float:
        score = 0.0
        if index == 0:
            score += 4.0
        elif index == 1:
            score += 3.0
        elif index < 4:
            score += 1.5

        word_count = len(sentence.split())
        if 8 <= word_count <= 40:
            score += 1.0
        elif word_count < 6:
            score -= 2.0

        lower = sentence.lower()
        score += 0.4 * sum(1 for kw in self.BUSINESS_KEYWORDS if kw in lower)

        title_words = set(re.findall(r"[a-z]{4,}", headline.lower()))
        body_words = set(re.findall(r"[a-z]{4,}", lower))
        if title_words:
            score += 2.0 * len(title_words & body_words) / len(title_words)

        return score

    def summarize(self, headline: str, content: str, source_name: str = "") -> str:
        """Generate a coherent ~60 word summary from article text."""
        text = self._clean(content)
        sentences = [s for s in self._split_sentences(text) if not self._is_junk(s)]

        if not sentences:
            fallback = self._clean(headline).rstrip(".")
            return f"{fallback}." if fallback else "Summary unavailable."

        scored = sorted(
            ((self._score(s, i, headline), i, s) for i, s in enumerate(sentences)),
            key=lambda t: (-t[0], t[1]),
        )

        selected: List[tuple] = []
        word_total = 0
        for _, idx, sentence in scored:
            w = len(sentence.split())
            if word_total + w > self.max_words:
                continue
            selected.append((idx, sentence))
            word_total += w
            if len(selected) >= 4:
                break

        selected.sort(key=lambda t: t[0])
        summary = " ".join(s for _, s in selected)

        if len(summary.split()) > self.max_words:
            kept = []
            for _, sentence in selected:
                if len(" ".join(kept + [sentence]).split()) > self.max_words:
                    break
                kept.append(sentence)
            summary = " ".join(kept)

        if not summary:
            fallback = self._clean(headline).rstrip(".")
            return f"{fallback}." if fallback else "Summary unavailable."

        if not summary.endswith((".", "!", "?")):
            summary = summary.rsplit(" ", 1)[0] + "."
        return summary

    def get_info(self) -> Dict[str, Any]:
        return {
            "model_name": self.model_name,
            "model_version": self.model_version,
            "type": "extractive",
            "max_words": self.max_words,
        }


class LlamaCppSummarizer:
    """llama.cpp local inference summarizer."""

    def __init__(
        self,
        model_path: str,
        llm_binary: str = "llama-cli",
        max_words: int = SUMMARY_MAX_WORDS,
        temperature: float = 0.3,
    ):
        self.model_path = model_path
        self.llm_binary = llm_binary
        self.max_words = max_words
        self.temperature = temperature
        self.model_name = "qwen3-4b-instruct-2507"
        self.model_version = "q4_k_m"

    def summarize(self, headline: str, content: str, source_name: str = "") -> str:
        """Generate summary using local llama.cpp inference."""
        article_text = f"{headline}. {content}".strip()[:3000]
        prompt = SUMMARY_PROMPT_TEMPLATE.format(article_text=article_text)

        try:
            result = subprocess.run(
                [
                    self.llm_binary,
                    "-m", self.model_path,
                    "-p", prompt,
                    "-n", "100",
                    "--temp", str(self.temperature),
                ],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            output = result.stdout.strip()
            if "Summary:" in output:
                output = output.split("Summary:", 1)[1].strip()
            return output[:600]
        except Exception as exc:
            return f"Summarization error: {exc}"

    def get_info(self) -> Dict[str, Any]:
        return {
            "model_name": self.model_name,
            "model_version": self.model_version,
            "type": "llama.cpp",
            "model_path": self.model_path,
            "max_words": self.max_words,
        }


def get_summarizer(
    model_type: str = "mock",
    model_path: Optional[str] = None,
    llm_binary: str = "llama-cli",
    max_words: int = SUMMARY_MAX_WORDS,
    temperature: float = 0.3,
):
    """Factory function to return the configured summarizer."""
    if model_type == "llama.cpp" and model_path:
        return LlamaCppSummarizer(
            model_path=model_path,
            llm_binary=llm_binary,
            max_words=max_words,
            temperature=temperature,
        )
    return MockSummarizer(max_words=max_words)


def get_configured_summarizer():
    """Build a summarizer instance from config/config.yaml."""
    try:
        from config import get_section

        cfg = get_section("summarization")
    except Exception:
        cfg = {}
    return get_summarizer(
        model_type=str(cfg.get("provider") or "mock"),
        model_path=str(cfg.get("model_path") or "").strip() or None,
        llm_binary=str(cfg.get("llm_binary") or "llama-cli"),
        max_words=int(cfg.get("max_words") or SUMMARY_MAX_WORDS),
        temperature=float(cfg.get("temperature") or 0.3),
    )


def upsert_story_summary(conn, story_id: int, summary: str, summarizer) -> None:
    """Store a story summary in both article_summaries and stories.summary_60."""
    existing = conn.execute(
        "SELECT id FROM article_summaries WHERE story_id = ? ORDER BY id DESC LIMIT 1",
        (story_id,),
    ).fetchone()

    if existing:
        conn.execute(
            "UPDATE article_summaries SET summary = ?, generated_at = CURRENT_TIMESTAMP, "
            "model_name = ?, model_version = ? WHERE id = ?",
            (summary, summarizer.model_name, summarizer.model_version, existing["id"]),
        )
    else:
        conn.execute(
            """INSERT INTO article_summaries (story_id, summary, model_name, model_version,
                                              moderation_status, impact_score)
               VALUES (?, ?, ?, ?, 'pending', 0.0)""",
            (story_id, summary, summarizer.model_name, summarizer.model_version),
        )

    conn.execute(
        "UPDATE stories SET summary_60 = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (summary, story_id),
    )


def validate_summary_word_count(summary: str, max_words: int = SUMMARY_MAX_WORDS) -> str:
    """Reject visibly incomplete output and keep only complete sentences within the word limit."""
    text = re.sub(r"\\s+", " ", str(summary or "")).strip()
    if not text:
        return ""

    # Do not publish provider errors, dangling markup, or RSS fragments that
    # were turned into apparent sentences by blindly appending a full stop.
    if text.lower().startswith(("summarization error:", "error:", "unable to summarize")):
        return ""
    for opening, closing in (("[", "]"), ("(", ")"), ("{", "}")):
        if text.count(opening) > text.count(closing):
            return ""
    if re.search(r"(?:\\.\\.\\.|…|[,;:]|[-–—])\\s*[.!?]?$", text):
        return ""
    if re.search(
        r"\\b(?:and|or|as|with|to|for|of|in|on|at|by|from|that|which|while|because|but)\\s*[.!?]?$",
        text,
        re.IGNORECASE,
    ):
        return ""
    if not text.endswith((".", "!", "?")):
        return ""

    words = text.split()
    if len(words) <= max_words:
        return text

    trimmed = " ".join(words[:max_words])
    # Never cut a sentence in half just to hit the nominal word count.
    boundary = max(trimmed.rfind(". "), trimmed.rfind("! "), trimmed.rfind("? "))
    if boundary < 0:
        return ""
    return trimmed[: boundary + 1]


if __name__ == "__main__":
    summarizer = MockSummarizer()
    test_headline = "NVIDIA shares drop 10% after AI chip delay announcement"
    test_content = (
        "NVIDIA Corporation announced today that its next-generation AI chip "
        "has been delayed by three months due to manufacturing issues at TSMC. "
        "The delay affects major customers including Microsoft, Google, and Amazon "
        "who had placed orders for the new chips. NVIDIA's stock fell 10% in "
        "pre-market trading. Analysts say the delay could impact the company's "
        "revenue projections for the second half of the year."
    )
    summary = summarizer.summarize(test_headline, test_content, "TechCrunch")
    print(f"Summary ({len(summary.split())} words): {summary}")
