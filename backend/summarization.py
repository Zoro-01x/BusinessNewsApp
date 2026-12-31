"""AI Summarization Module for Business News App.

Supports:
1. Mock extractive summarizer (no local AI model needed)
2. llama.cpp local inference (production)
"""

import re
from difflib import SequenceMatcher

from text_cleaning import strip_headline_echo, strip_publisher_navigation, summary_gate_reason
import subprocess
from typing import Any, Dict, List, Optional

SUMMARY_MIN_WORDS = 55
SUMMARY_MAX_WORDS = 65

SUMMARY_PROMPT_TEMPLATE = """You are a business news analyst. Write a factual extractive summary of 55–65 words when the source supports it. The headline is context only and is excluded from the summary and word count. Do not repeat the headline. Focus on:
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
- Output 55–65 words when the source supports it; never exceed 65 words.
- Use complete source sentences only, preserving their original order.
- Do not repeat or include the headline.
- If the source is too short, return a shorter honest summary without padding.

Article:
{article_text}

Summary:"""


def clean_summary_text(text: str, author: str = "", headline: str = "") -> str:
    """Remove duplicated headlines, publisher navigation chrome, and metadata."""
    value = strip_publisher_navigation(re.sub(r"\s+", " ", str(text or "")).strip())
    title = str(headline or "").strip()
    if title and len(title.split()) >= 3:
        value = re.sub(re.escape(title), " ", value, flags=re.IGNORECASE)
    value = re.sub(r"^[\s|:—–-]+", "", value)
    value = re.sub(r"(?i)^Illustration:\s*Binay Sinha\s*", "", value)
    value = re.sub(r"(?i)^(?:illustration|photo(?:graph)?|image|graphic)\s*:\s*(?:by\s+)?[A-Z][A-Za-z.'’ -]{1,70}?(?=\s+[A-Z][a-z]|[|:—–,]|$)[|:—–,]?\s*", " ", value).strip()
    byline = re.sub(r"(?i)^by\s+", "", str(author or "")).strip()
    if byline:
        value = re.sub(r"(?i)^" + re.escape(byline) + r"\s*[:,—–-]?\s*", "", value).strip()
    value = strip_headline_echo(value, title)
    value = re.sub(r"(?i)^Subrata\s+Panda\s+(?=[A-Z])", "", value).strip()
    value = re.sub(r"(?i)\(\s*image\s*:\s*[^)]*\)", " ", value).strip()
    value = re.sub(r"(?i)^[A-Z][A-Za-z.'’-]*(?:\s+[A-Z][A-Za-z.'’-]*){1,3}\s+\d+\s+min\s+read\b", " ", value)
    value = re.sub(r"(?i)\blast updated\s*:?\s*.*?(?=\blisten to this article\b|$)", " ", value)
    value = re.sub(r"(?i)\blisten to this article\b", " ", value)
    value = re.sub(r"(?i)\b\d+\s+min(?:ute)?s?\s+read\b", " ", value)
    value = re.sub(r"(?i)\bimage\s*:\s*[^.!?]*(?:[.!?]|$)", " ", value)
    value = re.sub(r"(?i)\bWABetaInfo\b.*?(?:…|\.{3})\s*$", " ", value)
    markers = ("image:", "illustration:", "photo:", "min read", "last updated", "listen to this article", "all rights reserved", "advertisement", "related topics")
    sentences = re.split(r"(?<=[.!?])\s+", value)
    sentences = [sentence for sentence in sentences if not any(marker in sentence.casefold() for marker in markers) and not re.search(r"(?i)\bWABetaInfo\b", sentence)]
    cleaned = re.sub(r"\s+", " ", " ".join(sentences)).strip()
    if re.search(r"(?:\.{3,}|…+)\s*$", cleaned):
        cleaned = re.sub(r"(?:\.{3,}|…+)\s*$", "", cleaned).rstrip()
        last_complete = max(cleaned.rfind("."), cleaned.rfind("!"), cleaned.rfind("?"))
        cleaned = cleaned[:last_complete + 1] if last_complete >= 0 else ""
    return cleaned


class MockSummarizer:
    """Deterministic extractive summarizer that preserves complete source sentences."""

    JUNK_MARKERS = [
        "to play this video", "enable javascript", "video can not be played",
        "share close panel", "copy page link", "close live coverage",
        "read more about", "subsection", "published 1", "published 2",
        "sign up for", "newsletter", "cookie", "advertisement",
        "all rights reserved", "related topics", "more on this story",
    ]

    def __init__(self, max_words: int = SUMMARY_MAX_WORDS, min_words: int = SUMMARY_MIN_WORDS):
        self.model_name = "extractive-summarizer-v3"
        self.model_version = "0.3.0"
        self.max_words = min(int(max_words), SUMMARY_MAX_WORDS)
        self.min_words = min(int(min_words), self.max_words)

    def _clean(self, text: str) -> str:
        """Strip HTML tags and normalize whitespace."""
        if not text:
            return ""
        text = re.sub(r"<[^>]+>", " ", str(text))
        text = re.sub(r"&(?:[a-z]+|#\d+|#x[0-9a-f]+);", " ", text, flags=re.IGNORECASE)
        return re.sub(r"\s+", " ", text).strip()

    def _is_junk(self, sentence: str) -> bool:
        lowered = sentence.lower()
        return any(marker in lowered for marker in self.JUNK_MARKERS)

    @staticmethod
    def _is_quote_led(sentence: str) -> bool:
        """Skip quoted sentence fragments and common attribution-style quote leads."""
        value = (sentence or "").strip()
        if not value:
            return False
        if value[0] in {'"', "'", "“", "‘", "„", "‟"}:
            return True
        return bool(re.match(
            r"(?i)^(?:senior\s+management|management|company\s+officials?|"
            r"executives?|spokespeople|the\s+CEO|the\s+CFO)\s+(?:are|is)\s+responsible\b",
            value,
        ))

    @staticmethod
    def _split_sentences(text: str) -> List[str]:
        """Return complete sentences only; never promote an unfinished tail."""
        parts = re.split(
            r"(?<!\bMr)(?<!\bMrs)(?<!\bMs)(?<!\bDr)(?<!\bSt)(?<!\bvs)(?<!\bInc)(?<!\bLtd)(?<!\bU\.S)(?<!\bNo)([.!?]+)\s+",
            text,
        )
        sentences = []
        for index in range(0, len(parts) - 1, 2):
            sentence = (parts[index] + parts[index + 1]).strip()
            if sentence and sentence.endswith((".", "!", "?")):
                sentences.append(sentence)
        if parts:
            tail = parts[-1].strip()
            if tail and tail.endswith((".", "!", "?")) and not re.fullmatch(r"[.!?]+", tail):
                sentences.append(tail)
        return [sentence for sentence in sentences if len(sentence.split()) >= 4]

    @staticmethod
    def _normalized(text: str) -> str:
        return " ".join(re.findall(r"[a-z0-9]+", text.lower()))

    @classmethod
    def _near_duplicate(cls, first: str, second: str) -> bool:
        a, b = cls._normalized(first), cls._normalized(second)
        if not a or not b:
            return False
        return SequenceMatcher(None, a, b).ratio() >= 0.92

    def summarize(self, headline: str, content: str, source_name: str = "") -> str:
        """Select source-order sentences up to 65 words, targeting at least 55."""
        text = clean_summary_text(self._clean(content), headline=headline)
        sentences = [
            sentence for sentence in self._split_sentences(text)
            if not self._is_junk(sentence) and not self._is_quote_led(sentence)
        ]

        # A headline repeated verbatim or near-verbatim as the lead is not summary content.
        if sentences and self._near_duplicate(headline or "", sentences[0]):
            sentences = sentences[1:]

        unique_sentences: List[str] = []
        for sentence in sentences:
            if any(self._near_duplicate(sentence, prior) for prior in unique_sentences):
                continue
            unique_sentences.append(sentence)

        selected: List[str] = []
        word_total = 0
        cap = min(self.max_words, SUMMARY_MAX_WORDS)
        for sentence in unique_sentences:
            count = len(sentence.split())
            if word_total >= self.min_words:
                break
            if word_total + count <= cap:
                selected.append(sentence)
                word_total += count
            elif word_total >= 45:
                break
            # Below 45 words, skip an oversized sentence and try shorter later ones.

        summary = clean_summary_text(" ".join(selected), headline=headline)
        return summary if len(summary.split()) >= 25 else ""

    def get_info(self) -> Dict[str, Any]:
        return {
            "model_name": self.model_name,
            "model_version": self.model_version,
            "type": "extractive",
            "min_words": self.min_words,
            "max_words": min(self.max_words, SUMMARY_MAX_WORDS),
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
            output = clean_summary_text(output)
            if MockSummarizer._is_quote_led(output) or len(output.split()) < 40:
                return ""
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
    min_words: int = SUMMARY_MIN_WORDS,
):
    """Factory function to return the configured summarizer."""
    if model_type == "llama.cpp" and model_path:
        return LlamaCppSummarizer(
            model_path=model_path,
            llm_binary=llm_binary,
            max_words=max_words,
            temperature=temperature,
        )
    return MockSummarizer(max_words=max_words, min_words=min_words)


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
        min_words=int(cfg.get("min_words") or SUMMARY_MIN_WORDS),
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
    """Enforce the hard word cap and retain only complete sentences.

    The headline is not an input to this function and is never included in
    the count. An unfinished tail is discarded; no punctuation is invented.
    """
    summary = clean_summary_text(summary)
    cap = min(int(max_words), SUMMARY_MAX_WORDS)
    words = summary.split()
    last_complete = 0
    for index, word in enumerate(words[:cap], start=1):
        ending = word.rstrip("\"'”’)]}")
        if ending.endswith((".", "!", "?")):
            last_complete = index
    truncated = " ".join(words[:last_complete]) if last_complete else ""
    if not truncated or summary_gate_reason(truncated):
        return ""
    return truncated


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
