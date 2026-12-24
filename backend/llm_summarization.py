"""Free-tier LLM summarization with strict validation and bounded run budgets.

No provider SDKs are required: all APIs use the existing requests dependency.
"""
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

MIN_WORDS = 55
MAX_WORDS = 65
MAX_INPUT_WORDS = 1200
# Free Groq currently advertises 8K TPM / 10 RPM for GPT-OSS 20B.
# 1,200 words are roughly 1.8K input tokens; 18s leaves room for prompt/output tokens.
DEFAULT_PROVIDER_MIN_INTERVAL_SECONDS = 6.0
GROQ_MIN_INTERVAL_SECONDS = 18.0
MAX_LLM_SUMMARIES_PER_RUN = 15
MAX_LLM_BUDGET_SECONDS = 90.0
PER_CALL_TIMEOUT_SECONDS = 12
MAX_PROVIDER_ERROR_LOG_LINES = 30
_logger = logging.getLogger("businessnewsapp.llm")
ARTICLE_FETCH_TIMEOUT_SECONDS = 6

# The task instruction is deliberately explicit; the title is a separate
# context field and never included in the counted output.
SYSTEM_PROMPT = (
    "Write one neutral, factual news summary in 55 to 65 words. Use complete "
    "sentences and finish with sentence punctuation. Explain what happened, "
    "who is affected, and why it matters. Use only facts stated in the source; "
    "never invent figures, causes, forecasts, or details. Do not repeat or "
    "include the title. Return only the summary, with no heading or word count."
)

PROVIDERS = (
    {
        "name": "groq", "env": "GROQ_API_KEY",
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "model": "openai/gpt-oss-20b",
        "kind": "openai",
        "min_interval_seconds": GROQ_MIN_INTERVAL_SECONDS,
    },
    {
        "name": "gemini", "env": "GEMINI_API_KEY",
        "url": "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
        "model": "gemini-3.5-flash-lite",
        "kind": "gemini",
        "min_interval_seconds": DEFAULT_PROVIDER_MIN_INTERVAL_SECONDS,
    },
    {
        "name": "openrouter", "env": "OPENROUTER_API_KEY",
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "model": "nvidia/nemotron-3.5-lightning:free",
        "kind": "openai",
        "min_interval_seconds": DEFAULT_PROVIDER_MIN_INTERVAL_SECONDS,
    },
    # NVIDIA-hosted NIM free endpoints are developer/prototyping only and
    # NVIDIA says serving real end users requires an AI Enterprise license.
    # Deliberately not part of this production provider chain.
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


def _word_count(text):
    return len((text or "").strip().split())


def validate_llm_summary(summary, title=""):
    """Return a valid summary or empty string; never repair invalid model output."""
    if not isinstance(summary, str):
        return ""
    text = re.sub(r"\s+", " ", summary).strip().strip('"“”')
    if not text or _word_count(text) < MIN_WORDS or _word_count(text) > MAX_WORDS:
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


def _openai_call(provider, key, title, article, correction, timeout):
    prompt = (
        f"Title (context only; never repeat): {title}\n\n"
        f"Source article (facts only):\n{article}\n\n"
        f"{correction}\nReturn only the summary."
    )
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
            "max_tokens": 180,
            "stream": False,
        },
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    return data["choices"][0]["message"]["content"]


def _gemini_call(provider, key, title, article, correction, timeout):
    prompt = (
        f"{SYSTEM_PROMPT}\n\nTitle (context only; do not repeat): {title}\n\n"
        f"Source article:\n{article}\n\n{correction}\nReturn only the summary."
    )
    response = requests.post(
        provider["url"],
        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
        json={
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 180},
        },
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    return data["candidates"][0]["content"]["parts"][0]["text"]


def _provider_call(provider, key, title, article, correction, timeout):
    if provider["kind"] == "gemini":
        return _gemini_call(provider, key, title, article, correction, timeout)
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
        self.provider_error_log_lines = 0
        for provider in PROVIDERS:
            _logger.info("[llm] provider_config provider=%s configured=%s", provider["name"], bool(_clean_api_key(self.env.get(provider["env"]))))
        self.extractive = None

    def _available(self, provider):
        return bool(_clean_api_key(self.env.get(provider["env"])))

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
        return (any(self.env.get(p["env"]) for p in PROVIDERS)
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
        }

    def summarize(self, title, rss_text, source_name="", article_url="", hard_deadline=None):
        article = (rss_text or "").strip()
        article = " ".join(article.split()[:MAX_INPUT_WORDS])
        if not article:
            return self._fallback(title, article, source_name)

        configured = any(_clean_api_key(self.env.get(provider["env"])) for provider in PROVIDERS)
        if not configured or self.llm_attempted >= MAX_LLM_SUMMARIES_PER_RUN or self._remaining(hard_deadline) <= 0:
            return self._fallback(title, article, source_name)

        if _word_count(article) < 120:
            try:
                fetched = self.article_fetcher(article_url)
            except Exception:
                fetched = ""
            if _word_count(fetched) > _word_count(article):
                article = " ".join(fetched.split()[:MAX_INPUT_WORDS])

        self.llm_attempted += 1
        for provider in PROVIDERS:
            key = _clean_api_key(self.env.get(provider["env"]))
            if not key:
                continue
            if provider["name"] in self.provider_circuits:
                continue
            for attempt in range(2):
                if not self._pace_provider(provider, hard_deadline):
                    break
                remaining = self._remaining(hard_deadline)
                if remaining <= 0:
                    break
                timeout = min(PER_CALL_TIMEOUT_SECONDS, max(0.1, remaining))
                correction = ""
                if attempt:
                    correction = (
                        "Correction: the previous response failed validation. "
                        "Return 55-65 words, complete sentences, and final punctuation."
                    )
                    self.llm_retry += 1
                call_started = self.clock()
                self.provider_last_call[provider["name"]] = call_started
                try:
                    output = self.call_provider(
                        provider, key, title, article, correction, timeout
                    )
                except Exception as exc:
                    status, error_code, error_type, message = _safe_provider_error(exc, key, (title, article, correction))
                    name = provider["name"]
                    self.provider_errors[name] = self.provider_errors.get(name, 0) + 1
                    # Authentication/permission failures and every 429 (daily or per-minute)
                    # open a per-run circuit. Per-minute 429s are skipped for the rest of
                    # this run rather than sleeping/retrying into a shared quota wall.
                    if status in (401, 403, 429):
                        self.provider_circuits[name] = f"http_{status}"
                        _logger.warning("[llm] provider_circuit_open provider=%s reason=http_%s", name, status)
                    if self.provider_error_log_lines < MAX_PROVIDER_ERROR_LOG_LINES:
                        _logger.warning(
                            "[llm] provider_error provider=%s status=%s error_code=%s error_type=%s attempt=%s reason=%s",
                            name, status if status is not None else "none",
                            error_code or "none", error_type, attempt + 1, message,
                        )
                        self.provider_error_log_lines += 1
                    break
                finally:
                    self.provider_elapsed_ms += int((self.clock() - call_started) * 1000)
                valid = validate_llm_summary(output, title)
                if valid:
                    self.llm_ok += 1
                    self.provider_ok[provider["name"]] = self.provider_ok.get(provider["name"], 0) + 1
                    return valid, {
                        "model_name": provider["model"],
                        "model_version": provider["name"],
                        "provider": provider["name"],
                    }
                if attempt == 0:
                    continue
                break
        return self._fallback(title, article, source_name)

    def metrics(self):
        return {
            "llm_ok": self.llm_ok,
            "llm_retry": self.llm_retry,
            "llm_fallback_extractive": self.llm_fallback_extractive,
            "llm_attempted": self.llm_attempted,
            "llm_elapsed_ms": self.provider_elapsed_ms,
            "llm_provider_ok": dict(sorted(self.provider_ok.items())),
            "llm_provider_errors": dict(sorted(self.provider_errors.items())),
            "llm_provider_circuit_open": dict(sorted(self.provider_circuits.items())),
            "llm_provider_configured": {p["name"]: bool(_clean_api_key(self.env.get(p["env"]))) for p in PROVIDERS},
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
def _word_count(text):
    return len((text or "").strip().split())


def validate_llm_summary(summary, title=""):
    """Return a valid summary or empty string; never repair invalid model output."""
    if not isinstance(summary, str):
        return ""
    text = re.sub(r"\s+", " ", summary).strip().strip('"“”')
    if not text or _word_count(text) < MIN_WORDS or _word_count(text) > MAX_WORDS:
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


def _openai_call(provider, key, title, article, correction, timeout):
    prompt = (
        f"Title (context only; never repeat): {title}\n\n"
        f"Source article (facts only):\n{article}\n\n"
        f"{correction}\nReturn only the summary."
    )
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
            "max_tokens": 180,
            "stream": False,
        },
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    return data["choices"][0]["message"]["content"]


def _gemini_call(provider, key, title, article, correction, timeout):
    prompt = (
        f"{SYSTEM_PROMPT}\n\nTitle (context only; do not repeat): {title}\n\n"
        f"Source article:\n{article}\n\n{correction}\nReturn only the summary."
    )
    response = requests.post(
        provider["url"],
        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
        json={
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 180},
        },
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    return data["candidates"][0]["content"]["parts"][0]["text"]


def _provider_call(provider, key, title, article, correction, timeout):
    if provider["kind"] == "gemini":
        return _gemini_call(provider, key, title, article, correction, timeout)
    return _openai_call(provider, key, title, article, correction, timeout)


class SummaryRunBudget:
    """Shared, per-ingestion-run LLM budget and provider metrics."""

    def __init__(self, env=None, clock=time.monotonic, call_provider=None, article_fetcher=None):
        self.env = env if env is not None else os.environ
        self.clock = clock
        self.call_provider = call_provider or _provider_call
        self.article_fetcher = article_fetcher or fetch_article_text
        self.started = clock()
        self.deadline = self.started + MAX_LLM_BUDGET_SECONDS
        self.provider_elapsed_ms = 0
        self.llm_attempted = 0
        self.llm_ok = 0
        self.llm_retry = 0
        self.llm_fallback_extractive = 0
        self.provider_ok = {}
        self.provider_errors = {}
        self.provider_error_log_lines = 0
        for provider in PROVIDERS:
            _logger.info("[llm] provider_config provider=%s configured=%s", provider["name"], bool(_clean_api_key(self.env.get(provider["env"]))))
        self.extractive = None

    def _available(self, provider):
        return bool(_clean_api_key(self.env.get(provider["env"])))

    def _remaining(self, hard_deadline=None):
        # Provider budget measures time spent inside provider calls, not database,
        # feed, or dedup work. Fast failures therefore leave budget for fallback providers.
        provider_remaining = max(0.0, MAX_LLM_BUDGET_SECONDS - self.provider_elapsed_ms / 1000.0)
        if hard_deadline is None:
            return provider_remaining
        return min(provider_remaining, max(0.0, hard_deadline - self.clock()))

    def can_attempt(self, hard_deadline=None):
        return (any(self.env.get(p["env"]) for p in PROVIDERS)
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
        }

    def summarize(self, title, rss_text, source_name="", article_url="", hard_deadline=None):
        article = (rss_text or "").strip()
        article = " ".join(article.split()[:MAX_INPUT_WORDS])
        if not article:
            return self._fallback(title, article, source_name)

        configured = any(_clean_api_key(self.env.get(provider["env"])) for provider in PROVIDERS)
        if not configured or self.llm_attempted >= MAX_LLM_SUMMARIES_PER_RUN or self._remaining(hard_deadline) <= 0:
            return self._fallback(title, article, source_name)

        if _word_count(article) < 120:
            try:
                fetched = self.article_fetcher(article_url)
            except Exception:
                fetched = ""
            if _word_count(fetched) > _word_count(article):
                article = " ".join(fetched.split()[:MAX_INPUT_WORDS])

        self.llm_attempted += 1
        for provider in PROVIDERS:
            key = _clean_api_key(self.env.get(provider["env"]))
            if not key:
                continue
            for attempt in range(2):
                remaining = self._remaining(hard_deadline)
                if remaining <= 0:
                    break
                timeout = min(PER_CALL_TIMEOUT_SECONDS, max(0.1, remaining))
                correction = ""
                if attempt:
                    correction = (
                        "Correction: the previous response failed validation. "
                        "Return 55-65 words, complete sentences, and final punctuation."
                    )
                    self.llm_retry += 1
                call_started = self.clock()
                try:
                    output = self.call_provider(
                        provider, key, title, article, correction, timeout
                    )
                except Exception as exc:
                    status, error_code, error_type, message = _safe_provider_error(exc, key, (title, article, correction))
                    name = provider["name"]
                    self.provider_errors[name] = self.provider_errors.get(name, 0) + 1
                    if self.provider_error_log_lines < MAX_PROVIDER_ERROR_LOG_LINES:
                        _logger.warning(
                            "[llm] provider_error provider=%s status=%s error_code=%s error_type=%s attempt=%s reason=%s",
                            name, status if status is not None else "none",
                            error_code or "none", error_type, attempt + 1, message,
                        )
                        self.provider_error_log_lines += 1
                    break
                finally:
                    self.provider_elapsed_ms += int((self.clock() - call_started) * 1000)
                valid = validate_llm_summary(output, title)
                if valid:
                    self.llm_ok += 1
                    self.provider_ok[provider["name"]] = self.provider_ok.get(provider["name"], 0) + 1
                    return valid, {
                        "model_name": provider["model"],
                        "model_version": provider["name"],
                        "provider": provider["name"],
                    }
                if attempt == 0:
                    continue
                break
        return self._fallback(title, article, source_name)

    def metrics(self):
        return {
            "llm_ok": self.llm_ok,
            "llm_retry": self.llm_retry,
            "llm_fallback_extractive": self.llm_fallback_extractive,
            "llm_attempted": self.llm_attempted,
            "llm_elapsed_ms": self.provider_elapsed_ms,
            "llm_provider_ok": dict(sorted(self.provider_ok.items())),
            "llm_provider_errors": dict(sorted(self.provider_errors.items())),
            "llm_provider_configured": {p["name"]: bool(_clean_api_key(self.env.get(p["env"]))) for p in PROVIDERS},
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
