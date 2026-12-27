"""Free-tier LLM summarization with strict validation and bounded run budgets.

No provider SDKs are required: all APIs use the existing requests dependency.
"""
import difflib
import hashlib
import html
import ipaddress
import json
import logging
from html.parser import HTMLParser
import os
import re
import socket
import time
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

import requests

from reel_patterns import parse_pattern_output, plain_pattern_metadata

MIN_WORDS = 55
MAX_WORDS = 65
MAX_INPUT_WORDS = 300
# Free Groq currently advertises 8K TPM / 10 RPM for GPT-OSS 20B.
# 300 words are roughly 450 input tokens; keep enough room for the 55-65 word output.
DEFAULT_PROVIDER_MIN_INTERVAL_SECONDS = 6.0
GROQ_MIN_INTERVAL_SECONDS = 18.0
MAX_LLM_SUMMARIES_PER_RUN = 15
MAX_LLM_BUDGET_SECONDS = 90.0
PER_CALL_TIMEOUT_SECONDS = 12
CLOUDFLARE_PER_CALL_TIMEOUT_SECONDS = 20
MAX_PROVIDER_ERROR_LOG_LINES = 30
_logger = logging.getLogger("businessnewsapp.llm")


class CloudflareEmptyContentWithReasoningError(ValueError):
    """The model returned reasoning but no publishable assistant content."""

ARTICLE_FETCH_TIMEOUT_SECONDS = 6

# The task instruction is deliberately explicit; the title is a separate
# context field and never included in the counted output.
SYSTEM_PROMPT = (
    "You are Wordds' factual news editor. Classify the source into at most one pattern: "
    "your_money (EMI, tax, price, salary), gain_vs_lose (policy, budget, regulation with "
    "explicit winners and losers), hidden_reason (surprising company action and its stated "
    "reason), big_vs_small (startup versus giant or clear scale contrast), number_shock "
    "(material profit, loss, funding or users), what_next (pending merger, court, decision or "
    "review), mistake_fall (scam, shutdown, failure or removal), secret_winner (news about A "
    "where source identifies B as beneficiary). If none fits honestly, use plain_update. "
    "For plain_update, retain the original title as the plain-language headline and set hook_headline to an empty string. Never invent a curiosity hook when the source has no real stake or unresolved tension. Hook bar: create a reason to click, not merely shorten the headline. Lead with the person who bears the consequence when the source supports one; otherwise lead with a concrete business stake plus a real conflict or unresolved decision. A strong hook combines at least two of: affected person/business, tension or consequence, unresolved question/decision. Never lead with a company name when the source clearly identifies the affected borrower, worker, customer, farmer, saver or household. GOOD: 'Your mortgage payment could jump $1,066 when the reset hits'; 'India's IT jobs could face a new US policy test'; 'West Bengal farmers could receive ₹4,000–₹6,000 in the first payment'; 'Your PF transfer could stall over incorrect EPFO job dates'; 'Your grocery bill could rise as stores pass BNPL fees along'. BANNED: 'Housing sales fell 8% across nine cities' (headline restatement); 'Glean now plans hiring one month at a time' (company-first restatement); 'MacKenzie Scott gave away $1 billion in a single gift' (event-only restatement); 'Glean's hiring plan—here's why' (generic curiosity filler). Never use 'here's why', 'here is why', 'what you need to know' or 'everything you need to know'. Common spine: Hook -> Information Gap -> Payoff -> Next Loop; "
    "vary the internal order by pattern: your_money = personal consequence -> why it changes -> practical gain/loss -> next step; "
    "gain_vs_lose = change -> source-backed winners -> source-backed losers -> what is pending; "
    "hidden_reason = visible action -> stated underlying reason -> business consequence -> next development; "
    "big_vs_small = comparison -> measured gap -> why the gap matters -> next; "
    "number_shock = headline number -> scale/context -> driver -> consequence/next; "
    "what_next = current status -> unresolved decision -> next milestone -> affected parties; "
    "mistake_fall = failure -> what went wrong -> verified consequence -> response/next; "
    "secret_winner = visible story A -> source-identified beneficiary B -> why B benefits -> next; "
    "plain_update = direct factual order, no forced curiosity gap. Return one JSON object only with keys pattern, "
    "hook_headline, summary_60, what, why, gains, loses, what_next, source_sides_present. "
    "summary_60 must be 55–65 words in exactly four complete sentences; target exactly 60 words without filler. "
    "Use only source facts. Sentence 1 opens a genuine information gap; sentence 2 adds the key mechanism or conflict; sentence 3 pays off the hook with the strongest concrete fact; sentence 4 ends on a concrete consequence or supported next step. Never use the final sentence for a defensive caveat such as 'not confirmed', 'not a guarantee', 'the source does not say', 'not a typical result', 'no timetable', or 'not an approved rule'. If uncertainty matters, state it before the payoff. "
    "Hook is consequence-first, spoken language, one idea, 5–16 words. No jargon in hook (MPC, YoY, PLI, bps, GDP, NBFC, NPA, LTV, GCC etc.); explain inside "
    "summary. No fake shock, 'you won't believe', or hidden answer. gains and loses must be "
    "null unless each claim is explicitly supported by the source. what, why, gains, loses, "
    "what_next may be null. source_sides_present is true only when BOTH a gain and a loss are explicitly source-backed; otherwise false. Ban generic lines: investors will watch closely, remains to be seen, "
    "only time will tell, significant development. Hook promise must equal summary payoff; "
    "if not, use plain_update and leave hook_headline empty so the original headline is used."
)

PROVIDERS = (
    {
        "name": "cloudflare", "env": "CLOUDFLARE_API_TOKEN",
        "account_env": "CLOUDFLARE_ACCOUNT_ID",
        "model": "@cf/zai-org/glm-4.7-flash",
        "kind": "cloudflare",
        "min_interval_seconds": DEFAULT_PROVIDER_MIN_INTERVAL_SECONDS,
    },
    {
        "name": "groq", "env": "GROQ_API_KEY",
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "model": "openai/gpt-oss-20b",
        "kind": "openai",
        "min_interval_seconds": GROQ_MIN_INTERVAL_SECONDS,
    },
    {
        "name": "openrouter", "env": "OPENROUTER_API_KEY",
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "model": "nvidia/nemotron-3.5-lightning:free",
        "kind": "openai",
        "min_interval_seconds": DEFAULT_PROVIDER_MIN_INTERVAL_SECONDS,
    },
    # NVIDIA-hosted NIM free endpoints are developer/prototyping only and
    # deliberately not part of this production provider chain.
)

class _ArticleText(HTMLParser):
    SKIP = {"script", "style", "nav", "header", "footer", "aside", "form", "noscript"}
    BLOCK = {"p", "article", "main", "section", "h1", "h2", "h3", "br", "li"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip_depth += 1
        elif not self.skip_depth and tag in self.BLOCK:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1
        elif not self.skip_depth and tag in self.BLOCK:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.skip_depth and data.strip():
            self.parts.append(data.strip())


def _plain_text(value):
    parser = _ArticleText()
    try:
        parser.feed(value or "")
        parser.close()
    except Exception:
        return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", value or ""))).strip()
    return re.sub(r"\s+", " ", html.unescape(" ".join(parser.parts))).strip()


def _is_public_http_url(url):
    """Allow only HTTP(S) destinations whose resolved addresses are globally routable."""
    try:
        parsed = urlsplit(str(url))
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
            return False
        if parsed.username is not None or parsed.password is not None:
            return False
        host = parsed.hostname.rstrip(".").lower()
        if host in ("localhost", "metadata.google.internal") or host.endswith((".localhost", ".local", ".internal")):
            return False
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        try:
            addresses = [ipaddress.ip_address(host)]
        except ValueError:
            records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            addresses = [ipaddress.ip_address(record[4][0]) for record in records]
        return bool(addresses) and all(address.is_global for address in addresses)
    except (ValueError, OSError):
        return False


class _PublicRedirectHandler(HTTPRedirectHandler):
    """Revalidate every redirect target to prevent redirect-based SSRF."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urljoin(req.full_url, newurl)
        if not _is_public_http_url(target):
            raise URLError("Blocked non-public article redirect")
        return super().redirect_request(req, fp, code, msg, headers, target)


def fetch_article_text(url, opener=None):
    """Fetch public article pages only, with redirects revalidated and a six-second timeout."""
    if not _is_public_http_url(url):
        return ""
    try:
        if opener is None:
            opener = build_opener(_PublicRedirectHandler()).open
        request = Request(str(url), headers={"User-Agent": "BusinessNewsApp/1.0 (+news summarization)"})
        with opener(request, timeout=ARTICLE_FETCH_TIMEOUT_SECONDS) as response:
            content_type = response.headers.get("Content-Type", "")
            if content_type and "html" not in content_type.lower():
                return ""
            raw = response.read(2_000_000)
            charset = "utf-8"
            match = re.search(r"charset=([A-Za-z0-9_-]+)", content_type, re.I)
            if match:
                charset = match.group(1)
            return _plain_text(raw.decode(charset, errors="replace"))
    except Exception:
        # Article fetch failure must never interrupt ingestion or leak URLs/errors.
        return ""


def clean_summary_text(text):
    """Remove publisher metadata and incomplete author/source fragments."""
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    value = re.sub(r"(?i)\(\s*image\s*:\s*[^)]*\)", " ", value).strip()
    value = re.sub(
        r"(?i)^[A-Z][A-Za-z.'’-]*(?:\s+[A-Z][A-Za-z.'’-]*){1,3}\s+\d+\s+min\s+read\b",
        " ",
        value,
    )
    value = re.sub(
        r"(?i)\blast updated\s*:?\s*.*?(?=\blisten to this article\b|$)",
        " ",
        value,
    )
    value = re.sub(r"(?i)\blisten to this article\b", " ", value)
    value = re.sub(r"(?i)\b\d+\s+min(?:ute)?s?\s+read\b", " ", value)
    value = re.sub(r"(?i)\bimage\s*:\s*[^.!?]*(?:[.!?]|$)", " ", value)
    value = re.sub(r"(?i)\bWABetaInfo\b.*?(?:…|\.{3})\s*$", " ", value)
    markers = ("image:", "min read", "last updated", "listen to this article")
    sentences = re.split(r"(?<=[.!?])\s+", value)
    sentences = [
        sentence for sentence in sentences
        if not any(marker in sentence.casefold() for marker in markers)
        and not re.search(r"(?i)\bWABetaInfo\b", sentence)
    ]
    cleaned = re.sub(r"\s+", " ", " ".join(sentences)).strip()
    # An ellipsis marks an unfinished tail, not a sentence ending. Drop that
    # fragment and retain only the preceding complete sentence(s).
    if re.search(r"(?:\.{3,}|…+)\s*$", cleaned):
        cleaned = re.sub(r"(?:\.{3,}|…+)\s*$", "", cleaned).rstrip()
        last_complete = max(cleaned.rfind("."), cleaned.rfind("!"), cleaned.rfind("?"))
        cleaned = cleaned[:last_complete + 1] if last_complete >= 0 else ""
    return cleaned


def _word_count(text):
    return len((text or "").strip().split())


def _is_quote_led_summary(text):
    """Reject quoted openings and common quote-fragment leads."""
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    if not value:
        return False
    if value[0] in {'"', "'", "“", "‘", "„", "‟"}:
        return True
    return bool(re.match(
        r"(?i)^(?:senior\s+management|management|company\s+officials?|executives?|"
        r"spokespeople|the\s+CEO|the\s+CFO)\s+(?:are|is)\s+responsible\b",
        value,
    ))


def validate_llm_summary(summary, title=""):
    """Return a valid summary or empty string; never repair invalid model output."""
    if not isinstance(summary, str):
        return ""
    text = clean_summary_text(summary).strip('"“”')
    if _is_quote_led_summary(text):
        return ""
    if not text or _word_count(text) < max(40, MIN_WORDS) or _word_count(text) > MAX_WORDS:
        return ""
    if not re.search(r"[.!?][\"'”’)]?$", text):
        return ""
    if title:
        title_words = re.sub(r"[^a-z0-9]+", " ", title.casefold()).strip()
        summary_words = re.sub(r"[^a-z0-9]+", " ", text.casefold())
        if title_words and title_words in summary_words:
            return ""
    return text



def _clean_api_key(value):
    """Normalize secret values supplied by CI/local env without logging them."""
    if value is None:
        return ""
    return str(value).strip().strip("\"'").strip()


def _safe_provider_error(exc, key, sensitive_values=()):
    """Return short, sanitized provider diagnostics; never log request/key material."""
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    code = ""
    reason = ""
    error_type = type(exc).__name__
    if response is not None:
        try:
            payload = response.json()
        except Exception:
            payload = {}
        error = payload.get("error", payload) if isinstance(payload, dict) else {}
        if isinstance(error, dict):
            code = error.get("status") or error.get("code") or error.get("reason") or ""
            reason = error.get("message") or error.get("detail") or ""
            error_type = error.get("type") or error_type

    secrets = [str(v) for v in (key, *sensitive_values) if v]

    def redact(value):
        value = str(value or "")
        for secret in secrets:
            value = value.replace(secret, "[redacted]")
        value = re.sub(r"(?i)bearer\s+[^\s,;]+", "Bearer [redacted]", value)
        value = re.sub(r"(?i)(?:gsk_[A-Za-z0-9_-]{8,}|sk-[A-Za-z0-9_-]{8,}|AIza[A-Za-z0-9_-]{8,})", "[redacted]", value)
        value = re.sub(r"(?<![A-Za-z0-9])[A-Za-z0-9_-]{32,}(?![A-Za-z0-9])", "[redacted]", value)
        return re.sub(r"\s+", " ", value).strip()[:120]

    safe_code = redact(code)
    safe_type = re.sub(r"[^A-Za-z0-9_.-]", "", str(error_type or ""))[:40] or "ProviderError"
    safe_reason = redact(reason)
    if not safe_reason:
        safe_reason = "HTTP response error" if status is not None else "Provider transport error"
    return status, safe_code or "none", safe_type, safe_reason



def _split_rankable_sentences(article):
    return [part.strip() for part in re.findall(r"[^.!?]+[.!?]+|[^.!?]+$", article or "") if part.strip()]


def _sentence_has_named_entity(sentence):
    words = re.findall(r"\b[A-Z][A-Za-z0-9&.'’-]*\b", sentence or "")
    return len(words) >= 2 or bool(re.search(r"\b[A-Z]{2,}\b", sentence or ""))


def compress_article_input(article, title="", max_words=MAX_INPUT_WORDS):
    """Select high-value sentences; keep the lead and all figure/name sentences within cap."""
    original = " ".join((article or "").split())
    before = _word_count(original)
    if not original or max_words <= 0:
        return "", before
    sentences = _split_rankable_sentences(original)
    if not sentences:
        return " ".join(original.split()[:max_words]), before
    title_terms = set(re.findall(r"[a-z0-9]+", (title or "").casefold()))
    frequencies = {}
    for word in re.findall(r"[a-z0-9]{3,}", original.casefold()):
        frequencies[word] = frequencies.get(word, 0) + 1
    scored = []
    for index, sentence in enumerate(sentences):
        terms = {word.casefold() for word in re.findall(r"[A-Za-z0-9][A-Za-z0-9'’-]*", sentence)}
        overlap = len(terms & title_terms)
        numeric = bool(re.search(r"\d", sentence))
        named = _sentence_has_named_entity(sentence)
        rarity = sum(1.0 / frequencies.get(word, 1) for word in terms)
        score = overlap * 4.0 + rarity + (8.0 if numeric else 0.0) + (6.0 if named else 0.0)
        scored.append((index, sentence, score, numeric or named))
    selected = {0, 1} & set(range(len(sentences)))
    priority = sorted((x for x in scored if x[3] and x[0] not in selected), key=lambda x: (-x[2], x[0]))
    ranked = sorted((x for x in scored if x[0] not in selected and not x[3]), key=lambda x: (-x[2], x[0]))
    chosen, used = [], 0
    for index in sorted(selected):
        words, room = sentences[index].split(), max_words - used
        if room <= 0: break
        chosen.append((index, " ".join(words[:room])))
        used += min(len(words), room)
    for index, sentence, _score, _special in priority + ranked:
        if used >= max_words: break
        words, room = sentence.split(), max_words - used
        chosen.append((index, " ".join(words[:room])))
        used += min(len(words), room)
    chosen.sort(key=lambda x: x[0])
    return " ".join(sentence for _index, sentence in chosen), before


def _normalized_headline(title):
    return " ".join(re.findall(r"[a-z0-9]+", (title or "").casefold()))


def _headline_hash(title):
    return hashlib.sha256(_normalized_headline(title).encode("utf-8")).hexdigest()


def _provider_user_prompt(title, article, correction):
    marker = "RETRY_ONLY:"
    if (correction or "").startswith(marker):
        return correction[len(marker):].strip() + "\nReturn only the corrected summary."
    return (
        f"Title (context only; never repeat): {title}\n\n"
        f"Source article (facts only):\n{article}\n\n"
        f"{correction}\nReturn only the summary."
    )

def _openai_call(provider, key, title, article, correction, timeout):
    prompt = _provider_user_prompt(title, article, correction)
    response = requests.post(
        provider["url"],
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={
            "model": provider["model"],
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.1,
            "max_tokens": 500,
            "stream": False,
        },
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    return data["choices"][0]["message"]["content"]


def _cloudflare_call(provider, key, title, article, correction, timeout):
    prompt = _provider_user_prompt(title, article, correction)
    response = requests.post(
        provider["url"],
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": 800,
            "temperature": 0.1,
            # GLM-4.7-Flash supports these Workers AI chat-completion inputs.
            # Disable hidden reasoning so the output budget is used for the summary.
            "reasoning_effort": None,
            "chat_template_kwargs": {"enable_thinking": False},
        },
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    _log_cloudflare_response_diagnostics(data)
    if isinstance(data, dict) and data.get("success") is False:
        raise requests.HTTPError("Cloudflare Workers AI request failed", response=response)
    output = _extract_cloudflare_output(data)
    if output is None:
        if _cloudflare_has_empty_content_with_reasoning(data):
            _logger.warning("[llm] cloudflare_empty_content_with_reasoning")
            raise CloudflareEmptyContentWithReasoningError(
                "Cloudflare returned reasoning_content without publishable content"
            )
        # Log schema and sanitized API error metadata only. Never log model output.
        result = data.get("result") if isinstance(data, dict) else None
        result_type = type(result).__name__
        result_keys = (
            ",".join(sorted(key for key in result if isinstance(key, str)))
            if isinstance(result, dict) else "none"
        )
        success = data.get("success") if isinstance(data, dict) else None
        safe_success = _sanitize_cloudflare_diagnostic(success, (key, title, article, correction))
        errors = []
        if isinstance(data, dict):
            errors.extend(_format_cloudflare_errors(data.get("errors"), (key, title, article, correction)))
            if isinstance(result, dict):
                errors.extend(_format_cloudflare_errors(result.get("errors"), (key, title, article, correction)))
        _logger.warning(
            "[llm] cloudflare_response_parse_failed result_type=%s result_keys=%s success=%s errors=%s",
            result_type, result_keys, safe_success or "none", ";".join(errors)[:500] or "none",
        )
        raise ValueError("Unrecognized Cloudflare Workers AI response shape")
    return output



def _cloudflare_chat_parts(data):
    """Return the chat choices and usage object from supported response envelopes."""
    if not isinstance(data, dict):
        return [], {}
    result = data.get("result")
    choices = result.get("choices") if isinstance(result, dict) else None
    if choices is None:
        choices = data.get("choices")
    usage = data.get("usage")
    if not isinstance(usage, dict) and isinstance(result, dict):
        usage = result.get("usage")
    return (choices if isinstance(choices, list) else [],
            usage if isinstance(usage, dict) else {})


def _cloudflare_has_empty_content_with_reasoning(data):
    """Detect reasoning-only chat output; reasoning must never become a summary."""
    choices, _usage = _cloudflare_chat_parts(data)
    for choice in choices:
        if not isinstance(choice, dict):
            continue
        message = choice.get("message")
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        reasoning = message.get("reasoning_content")
        content_empty = content is None or content == "" or content == []
        reasoning_present = isinstance(reasoning, str) and bool(reasoning.strip())
        if content_empty and reasoning_present:
            return True
    return False


def _log_cloudflare_response_diagnostics(data):
    """Log response structure and token counts only; never log generated text."""
    choices, usage = _cloudflare_chat_parts(data)
    first = choices[0] if choices and isinstance(choices[0], dict) else {}
    message = first.get("message") if isinstance(first.get("message"), dict) else {}
    content = message.get("content")
    if isinstance(content, str):
        content_type, content_length = "str", len(content)
    elif isinstance(content, list):
        content_type = "list"
        content_length = sum(
            len(part.get("text", "")) for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        )
    elif content is None:
        content_type, content_length = "none", 0
    else:
        content_type, content_length = type(content).__name__, 0
    reasoning = message.get("reasoning_content")
    reasoning_length = len(reasoning) if isinstance(reasoning, str) else 0
    choice_keys = ",".join(sorted(str(k) for k in first.keys())) or "none"
    message_keys = ",".join(sorted(str(k) for k in message.keys())) or "none"
    finish_reason = _sanitize_cloudflare_diagnostic(first.get("finish_reason")) or "none"
    details = usage.get("completion_tokens_details") or {}
    reasoning_tokens = details.get("reasoning_tokens", "none") if isinstance(details, dict) else "none"
    _logger.info(
        "[llm] cloudflare_response_diagnostics choices_length=%s choice_keys=%s "
        "message_keys=%s finish_reason=%s content_type=%s content_length=%s "
        "reasoning_content_length=%s usage_prompt_tokens=%s usage_completion_tokens=%s "
        "usage_total_tokens=%s usage_reasoning_tokens=%s",
        len(choices), choice_keys, message_keys, finish_reason, content_type,
        content_length, reasoning_length, usage.get("prompt_tokens", "none"),
        usage.get("completion_tokens", "none"), usage.get("total_tokens", "none"),
        reasoning_tokens,
    )


def _sanitize_cloudflare_diagnostic(value, sensitive_values=()):
    """Sanitize and truncate diagnostic scalars without exposing model/request content."""
    text = str(value or "")
    for secret in (str(item) for item in sensitive_values if item):
        text = text.replace(secret, "[redacted]")
    text = re.sub(r"(?i)bearer\s+[^\s,;]+", "Bearer [redacted]", text)
    text = re.sub(r"(?i)(?:gsk_[A-Za-z0-9_-]{8,}|sk-[A-Za-z0-9_-]{8,}|AIza[A-Za-z0-9_-]{8,})", "[redacted]", text)
    text = re.sub(r"(?<![A-Za-z0-9])[A-Za-z0-9_-]{32,}(?![A-Za-z0-9])", "[redacted]", text)
    return re.sub(r"[\r\n\t]+", " ", text).strip()[:120]


def _format_cloudflare_errors(errors, sensitive_values=()):
    """Format only error code/message fields; never serialize arbitrary API payloads."""
    if isinstance(errors, dict):
        errors = [errors]
    if not isinstance(errors, list):
        return []
    formatted = []
    for error in errors[:5]:
        if not isinstance(error, dict):
            continue
        code = _sanitize_cloudflare_diagnostic(
            error.get("code") or error.get("status") or error.get("type"), sensitive_values
        )
        message = _sanitize_cloudflare_diagnostic(
            error.get("message") or error.get("detail"), sensitive_values
        )
        if code or message:
            formatted.append(f"{code or 'unknown'}:{message or 'no message'}")
    return formatted


def _extract_cloudflare_output(data):
    """Extract text from native Workers AI and OpenAI-compatible response envelopes."""
    if not isinstance(data, dict):
        return None

    # Native Workers AI REST text-generation response: {result: {response: "..."}}
    result = data.get("result")
    if isinstance(result, str) and result.strip():
        return result
    if isinstance(result, dict):
        response_text = result.get("response")
        if isinstance(response_text, str) and response_text.strip():
            return response_text
        choices = result.get("choices")
    else:
        choices = None

    # Chat-completion models may expose choices inside the REST result envelope
    # or directly at the top level (OpenAI-compatible response).
    if choices is None:
        choices = data.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            message = first.get("message")
            if isinstance(message, dict):
                content = message.get("content")
                if isinstance(content, str) and content.strip():
                    return content
                if isinstance(content, list):
                    parts = [
                        part.get("text", "")
                        for part in content
                        if isinstance(part, dict) and isinstance(part.get("text"), str)
                    ]
                    joined = "".join(parts).strip()
                    if joined:
                        return joined
            # Text-generation adapters can put the completion directly on a choice.
            choice_text = first.get("text")
            if isinstance(choice_text, str) and choice_text.strip():
                return choice_text
    return None


def _provider_call(provider, key, title, article, correction, timeout):
    if provider["kind"] == "cloudflare":
        return _cloudflare_call(provider, key, title, article, correction, timeout)
    return _openai_call(provider, key, title, article, correction, timeout)


class SummaryRunBudget:
    """Shared, per-ingestion-run LLM budget and provider metrics."""

    def __init__(self, env=None, clock=time.monotonic, call_provider=None, article_fetcher=None, sleeper=time.sleep):
        self.env = env if env is not None else os.environ
        self.clock = clock
        self.call_provider = call_provider or _provider_call
        self.article_fetcher = article_fetcher or fetch_article_text
        self.sleeper = sleeper
        self.provider_last_call = {}
        self.provider_circuits = {}
        self.started = clock()
        self.deadline = self.started + MAX_LLM_BUDGET_SECONDS
        self.provider_elapsed_ms = 0
        self.llm_attempted = 0
        self.llm_ok = 0
        self.llm_retry = 0
        self.llm_fallback_extractive = 0
        self.provider_ok = {}
        self.provider_errors = {}
        self.llm_empty_content_with_reasoning = 0
        self.provider_error_log_lines = 0
        self.last_raw_output = None
        self.last_raw_provider = None
        self.last_raw_model = None
        self.llm_input_words_total = 0
        self.llm_input_words_calls = 0
        self.retry_input_words = 0
        self.summary_validation_failures = 0
        self.summary_word_count_distribution = {"under_55": 0, "55_to_65": 0, "over_65": 0}
        self.summary_word_count_total = 0
        self.summary_word_count_min = None
        self.summary_word_count_max = None
        self.cluster_reuse = 0
        self.llm_skipped_irrelevant = 0
        self.cluster_summaries = []
        for provider in PROVIDERS:
            _logger.info("[llm] provider_config provider=%s configured=%s", provider["name"], self._provider_configured(provider))
        self.extractive = None

    def _available(self, provider):
        return self._provider_configured(provider)

    def _provider_configured(self, provider):
        if not _clean_api_key(self.env.get(provider["env"])):
            return False
        account_env = provider.get("account_env")
        return not account_env or bool(_clean_api_key(self.env.get(account_env)))

    def _pace_provider(self, provider, hard_deadline=None):
        """Wait for this provider's minimum call interval; never exceed the run deadline."""
        name = provider["name"]
        last_call = self.provider_last_call.get(name)
        if last_call is None:
            return True
        interval = float(provider.get("min_interval_seconds", DEFAULT_PROVIDER_MIN_INTERVAL_SECONDS))
        wait_seconds = max(0.0, last_call + interval - self.clock())
        if wait_seconds <= 0:
            return True
        if wait_seconds >= self._remaining(hard_deadline):
            return False
        self.sleeper(wait_seconds)
        return True

    def _remaining(self, hard_deadline=None):
        # Provider budget measures time spent inside provider calls, not database,
        # feed, or dedup work. Fast failures therefore leave budget for fallback providers.
        provider_remaining = max(0.0, MAX_LLM_BUDGET_SECONDS - self.provider_elapsed_ms / 1000.0)
        if hard_deadline is None:
            return provider_remaining
        return min(provider_remaining, max(0.0, hard_deadline - self.clock()))

    def can_attempt(self, hard_deadline=None):
        return (any(self._provider_configured(p) for p in PROVIDERS)
                and self.llm_attempted < MAX_LLM_SUMMARIES_PER_RUN
                and self._remaining(hard_deadline) > 0)

    def _fallback(self, title, article, source_name=""):
        if self.extractive is None:
            from summarization import MockSummarizer
            self.extractive = MockSummarizer()
        self.llm_fallback_extractive += 1
        summary = self.extractive.summarize(title, article, source_name)
        return summary, {
            "model_name": self.extractive.model_name,
            "model_version": self.extractive.model_version,
            "provider": "extractive",
            **plain_pattern_metadata(),
        }

    def _cluster_match(self, title):
        normalized = _normalized_headline(title)
        if not normalized: return None
        fingerprint = _headline_hash(title)
        tokens = set(normalized.split())
        for item in self.cluster_summaries:
            if item["hash"] == fingerprint: return item
            other_tokens = set(item["normalized"].split())
            if (len(tokens) >= 3 and len(other_tokens) >= 3
                    and difflib.SequenceMatcher(None, normalized, item["normalized"]).ratio() >= 0.92
                    and len(tokens & other_tokens) / max(1, len(tokens | other_tokens)) >= 0.82):
                return item
        return None

    def _remember_cluster(self, title, summary, metadata):
        normalized = _normalized_headline(title)
        if normalized and summary:
            self.cluster_summaries.append({"hash": _headline_hash(title), "normalized": normalized,
                                           "summary": summary, "metadata": dict(metadata)})

    def summarize(self, title, rss_text, source_name="", article_url="", hard_deadline=None, classification=None):
        article = (rss_text or "").strip()
        if not article:
            return self._fallback(title, article, source_name)
        cluster = self._cluster_match(title)
        if cluster is not None:
            self.cluster_reuse += 1
            return cluster["summary"], dict(cluster["metadata"])
        if classification is not None and str(classification.get("category_slug") or "").casefold() == "uncategorized":
            self.llm_skipped_irrelevant += 1
            result = self._fallback(title, article, source_name)
            self._remember_cluster(title, result[0], result[1])
            _logger.info("[llm] skipped_irrelevant headline_hash=%s", _headline_hash(title))
            return result
        configured = any(self._provider_configured(provider) for provider in PROVIDERS)
        if not configured or self.llm_attempted >= MAX_LLM_SUMMARIES_PER_RUN or self._remaining(hard_deadline) <= 0:
            result = self._fallback(title, article, source_name)
            self._remember_cluster(title, result[0], result[1])
            return result
        if _word_count(article) < 120:
            try: fetched = self.article_fetcher(article_url)
            except Exception: fetched = ""
            if _word_count(fetched) > _word_count(article):
                article = fetched
        compressed_article, input_words_before = compress_article_input(article, title)
        input_words_after = _word_count(compressed_article)
        self.llm_input_words_total += input_words_after
        self.llm_input_words_calls += 1
        _logger.info("[llm] input_compression input_words_before=%s input_words_after=%s",
                     input_words_before, input_words_after)
        self.llm_attempted += 1
        for provider in PROVIDERS:
            key = _clean_api_key(self.env.get(provider["env"]))
            if not self._provider_configured(provider) or provider["name"] in self.provider_circuits:
                continue
            for attempt in range(2):
                if not self._pace_provider(provider, hard_deadline): break
                remaining = self._remaining(hard_deadline)
                if remaining <= 0: break
                timeout_cap = CLOUDFLARE_PER_CALL_TIMEOUT_SECONDS if provider["kind"] == "cloudflare" else PER_CALL_TIMEOUT_SECONDS
                timeout = min(timeout_cap, max(0.1, remaining))
                correction, call_title, call_article = "", title, compressed_article
                if attempt:
                    previous_candidate = previous_output
                    try:
                        previous_cleaned = str(previous_output or "").strip()
                        previous_cleaned = re.sub(r"^\s*```(?:json)?\s*|\s*```$", "", previous_cleaned, flags=re.I)
                        previous_candidate = json.loads(previous_cleaned).get("summary_60", previous_output)
                    except (ValueError, TypeError, AttributeError):
                        pass
                    previous_count = _word_count(previous_candidate)
                    if previous_count < 60:
                        adjustment = f"add exactly {60 - previous_count} words"
                    elif previous_count > 60:
                        adjustment = f"remove exactly {previous_count - 60} words"
                    else:
                        adjustment = "keep exactly 60 words"
                    correction = (
                        "RETRY_ONLY: The previous summary was "
                        f"{previous_count} words. To target exactly 60 words, {adjustment}. "
                        "Write exactly four complete sentences in the accepted 55–65 word range; do not pad with filler. "
                        f"Previous summary for factual continuity: {previous_candidate}\n"
                        "Return the complete required JSON object again. Keep the hook consequence-first "
                        "and distinct from the title. Sentence 3 must pay off the hook. Sentence 4 must "
                        "end with a concrete consequence or supported next step, never a defensive caveat. "
                        "Use only facts in the supplied source context and preserve their direction."
                    )
                    call_title, call_article = "", ""
                    self.llm_retry += 1
                    self.retry_input_words += _word_count(correction)
                call_started = self.clock()
                self.provider_last_call[provider["name"]] = call_started
                try:
                    call_config = provider
                    if provider["kind"] == "cloudflare":
                        account_id = _clean_api_key(self.env.get(provider["account_env"]))
                        call_config = {**provider, "url": f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{provider['model']}"}
                    output = self.call_provider(call_config, key, call_title, call_article, correction, timeout)
                    self.last_raw_output = output
                    self.last_raw_provider = provider["name"]
                    self.last_raw_model = provider["model"]
                except Exception as exc:
                    if isinstance(exc, CloudflareEmptyContentWithReasoningError):
                        self.llm_empty_content_with_reasoning += 1
                    status, error_code, error_type, message = _safe_provider_error(exc, key, (title, article, correction))
                    name = provider["name"]
                    self.provider_errors[name] = self.provider_errors.get(name, 0) + 1
                    if status in (401, 403, 429):
                        self.provider_circuits[name] = f"http_{status}"
                        _logger.warning("[llm] provider_circuit_open provider=%s reason=http_%s", name, status)
                    if self.provider_error_log_lines < MAX_PROVIDER_ERROR_LOG_LINES:
                        _logger.warning("[llm] provider_error provider=%s status=%s error_code=%s error_type=%s attempt=%s reason=%s",
                                        name, status if status is not None else "none", error_code or "none",
                                        error_type, attempt + 1, message)
                        self.provider_error_log_lines += 1
                    break
                finally:
                    self.provider_elapsed_ms += int((self.clock() - call_started) * 1000)
                parsed = parse_pattern_output(output, title, validate_llm_summary, source_text=article, source_url=article_url)
                if parsed:
                    valid, pattern_metadata = parsed
                    self.llm_ok += 1
                    self.provider_ok[provider["name"]] = self.provider_ok.get(provider["name"], 0) + 1
                    metadata = {"model_name": provider["model"], "model_version": provider["name"],
                                "provider": provider["name"], **pattern_metadata}
                    self._remember_cluster(title, valid, metadata)
                    return valid, metadata
                failed_output = output if isinstance(output, str) else str(output or "")
                failed_candidate = failed_output
                try:
                    failed_candidate = json.loads(failed_output).get("summary_60", failed_output)
                except (ValueError, TypeError, AttributeError):
                    pass
                failed_word_count = _word_count(failed_candidate)
                if failed_word_count < MIN_WORDS:
                    word_count_bucket = "under_55"
                elif failed_word_count > MAX_WORDS:
                    word_count_bucket = "over_65"
                else:
                    word_count_bucket = "55_to_65"
                self.summary_validation_failures += 1
                self.summary_word_count_distribution[word_count_bucket] += 1
                self.summary_word_count_total += failed_word_count
                self.summary_word_count_min = (
                    failed_word_count if self.summary_word_count_min is None
                    else min(self.summary_word_count_min, failed_word_count)
                )
                self.summary_word_count_max = (
                    failed_word_count if self.summary_word_count_max is None
                    else max(self.summary_word_count_max, failed_word_count)
                )
                _logger.warning(
                    "[llm] summary_validation_failed provider=%s attempt=%s word_count=%s bucket=%s",
                    provider["name"], attempt + 1, failed_word_count, word_count_bucket,
                )
                if attempt == 0:
                    previous_output = failed_output
                    continue
                break
        result = self._fallback(title, article, source_name)
        self._remember_cluster(title, result[0], result[1])
        return result

    def metrics(self):
        return {
            "llm_ok": self.llm_ok,
            "llm_retry": self.llm_retry,
            "llm_fallback_extractive": self.llm_fallback_extractive,
            "llm_attempted": self.llm_attempted,
            "llm_empty_content_with_reasoning": self.llm_empty_content_with_reasoning,
            "llm_elapsed_ms": self.provider_elapsed_ms,
            "llm_provider_ok": dict(sorted(self.provider_ok.items())),
            "llm_provider_errors": dict(sorted(self.provider_errors.items())),
            "llm_provider_circuit_open": dict(sorted(self.provider_circuits.items())),
            "llm_provider_configured": {p["name"]: self._provider_configured(p) for p in PROVIDERS},
            "provider_successes": dict(sorted(self.provider_ok.items())),
            "llm_input_words_total": self.llm_input_words_total,
            "llm_input_words_avg": round(self.llm_input_words_total / self.llm_input_words_calls, 2) if self.llm_input_words_calls else 0,
            "retry_input_words": self.retry_input_words,
            "summary_validation_failures": self.summary_validation_failures,
            "summary_word_count_distribution": dict(self.summary_word_count_distribution),
            "summary_word_count_min": self.summary_word_count_min,
            "summary_word_count_max": self.summary_word_count_max,
            "summary_word_count_avg": round(
                self.summary_word_count_total / self.summary_validation_failures, 2
            ) if self.summary_validation_failures else 0,
            "cluster_reuse": self.cluster_reuse,
            "llm_skipped_irrelevant": self.llm_skipped_irrelevant,
        }


def summarize_fixture(title, content, responses):
    """Test helper: deterministic mocked provider sequence; never calls a network."""
    provider = PROVIDERS[0]
    budget = SummaryRunBudget(
        env={"GROQ_API_KEY": "fixture"},
        call_provider=lambda *args: responses.pop(0),
        article_fetcher=lambda _url: "",
    )
    return budget.summarize(title, content, "Fixture"), budget.metrics()
