# Wordds

InShorts-style business news aggregator for entrepreneurs and executives. Delivers concise 60-word news summaries, impact-dimension filtering, single-story 9-dot analysis, and multi-story Connect-the-Dots synthesis.

## Project Structure

```text
BusinessNewsApp/
├── backend/
│   ├── main.py              # FastAPI app wiring, lifespan, static assets
│   ├── config.py            # YAML config loader (config/config.yaml)
│   ├── database.py          # SQLite connection, WAL setup, schema & seeding
│   ├── ingestion.py         # RSS ingestion, dedup, image resolution, tagging
│   ├── summarization.py     # Extractive & llama.cpp 60-word summarization
│   ├── analyse.py           # 9-dot single-story analysis
│   ├── connect_dots.py      # Multi-story Connect-the-Dots analysis
│   ├── poller.py            # Background RSS poller & summary backfill
│   └── routers/             # Modular FastAPI routers (system, stories, analysis, ingestion, moderation)
├── frontend/
│   ├── index.html           # Single-page UI markup
│   ├── styles.css           # Application styles
│   └── app.js               # Client state, filtering, modals & interactions
├── config/
│   └── config.yaml          # Application configuration
├── data/
│   ├── rss_feeds.txt        # Default RSS feed URLs
│   └── businessnews.db      # SQLite database (auto-initialized)
├── prompts/
│   ├── nine_dot.md          # 9-dot analysis prompt template
│   └── connect_dots.md      # Connect-the-Dots prompt template
├── scripts/                 # Maintenance and diagnostic CLI scripts
├── tests/                   # Automated verification & API test suite
├── tools/
│   └── cdp_debug/           # Optional browser CDP automation utilities
├── start.py                 # Application startup script
└── requirements.txt         # Python dependencies
```

## Quick Start

```powershell
pip install -r requirements.txt
python start.py
```

Then open `http://localhost:8000/app` (API docs at `http://localhost:8000/docs`).

## Running Tests

```powershell
python tests/test_ingestion_fix.py
python -m unittest discover -s tests -p "test_*.py"
```

## Key API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/health` | Health check |
| GET | `/app` | Frontend web UI |
| GET | `/categories` | Active categories with approved-story counts |
| GET | `/industries` | Active impact subcategories with counts |
| GET | `/impact-dimensions` | Impact dimension pills with counts |
| GET | `/stories` | Filtered, deduplicated story feed (`category`, `categories`, `industry`, `industries`, `impact`, `q`, `limit`, `offset`) |
| GET | `/stories/{id}` | Single story detail |
| GET | `/api/stories/{id}/analysis` | Saved 9-dot analysis for a story |
| POST | `/api/stories/{id}/analyse-9dot` | Generate & save 9-dot analysis |
| POST | `/api/stories/connect-dots` | Generate multi-story Connect-the-Dots analysis |
| POST | `/ingest` | Ingest enabled RSS feeds |
| GET/POST | `/sources` | List or add RSS sources |
| POST | `/summarize/{id}` | Summarize a single story |
| POST | `/summarize-all` | Fill missing summaries on approved stories |
| GET | `/moderation/pending` | Pending moderation queue |
| POST | `/moderation/{id}/approve` | Approve story |
| POST | `/moderation/{id}/reject` | Reject story |
| GET | `/stats` | Database & summarizer statistics |

## Read-only recent-story debug endpoint

GET /api/debug/recent?limit=20 returns a bounded JSON snapshot of recently ingested public stories and aggregate counts. The limit defaults to 20 and is clamped to 1–50. The endpoint performs read-only database queries and returns Cache-Control: no-store; it does not trigger ingestion or LLM work.

Example: https://business-news-app.vercel.app/api/debug/recent?limit=20

SECURITY WARNING: this endpoint must contain only fields already public on the site. Never add API keys, environment variables, database credentials or URLs, raw RSS/article content, internal errors, stack traces, file paths, or model request/response payloads.

## LLM summary providers (optional free tiers)

The scheduled ingestion job can use any subset of these GitHub Actions secrets. Missing keys are skipped; if every provider is absent or unavailable, the existing extractive summarizer is used. Keys are read only from environment variables and are never written to logs or the database.

| Order | Provider / model | Current free allowance | Notes |
|---|---|---|---|
| 1 | Groq — `openai/gpt-oss-20b` | Free plan: 10 requests/minute, 100 requests/day, 8,000 tokens/minute (model-specific limits can change). | Fast small open-weight instruct model. |
| 2 | Gemini — `gemini-3.5-flash-lite` | Google AI Studio free project quotas are project/model-specific. Google forum support confirmed the 3.5 Flash-Lite free tier shares the 3.1 Flash-Lite allowance reported as 15 RPM, 250,000 input TPM and 500 RPD; verify the actual quota shown for your project in AI Studio. | Low-latency Flash-Lite; free project must remain unbilled. |
| 3 | OpenRouter — `nvidia/nemotron-3.5-lightning:free` | Free model variants: 20 RPM and 50 requests/day without purchased credits. | Small-active-parameter MoE; model availability/capacity can vary. |

**NVIDIA NIM is intentionally not wired as provider 4.** NVIDIA documents free hosted NIM endpoints for prototyping/development, but its Developer Program does not cover real end-user production use; production requires an NVIDIA AI Enterprise license. An `NVIDIA_API_KEY` secret is therefore not needed for this production workflow.

### Create keys and add GitHub Actions secrets

1. **Groq:** create/sign in at [Groq Console](https://console.groq.com/), open [API Keys](https://console.groq.com/keys), create a key, then add it in the repository at **Settings → Secrets and variables → Actions → New repository secret** as `GROQ_API_KEY`.
2. **Gemini:** open [Google AI Studio API keys](https://aistudio.google.com/app/apikey), create a key in a project that remains on the unbilled Free tier, then add it as `GEMINI_API_KEY`. Check the project's [rate limits](https://aistudio.google.com/rate-limit) before relying on its quota.
3. **OpenRouter:** create/sign in at [OpenRouter](https://openrouter.ai/), create a key at [API Keys](https://openrouter.ai/settings/keys), keep requests on model IDs ending in `:free`, then add it as `OPENROUTER_API_KEY`.

You can configure only one, two, or all three secrets. Do not put keys in source files, YAML literals, logs, or local config committed to Git. The GitHub workflow passes the optional secrets as environment variables to the ingestion process.

### Summary safety and run limits

- Title is context only and excluded from the summary and word count.
- LLM output is accepted only at 55–65 whitespace-delimited words and with terminal sentence punctuation. Invalid output is retried once on that provider with a correction instruction, then the chain advances. Invalid model output is never stored.
- A run makes at most 15 LLM summary jobs, with a 90-second shared LLM budget and 12-second per-request timeout. Article-page fallback fetches use a 6-second timeout and standard-library HTML parsing.
- Remaining stories receive extractive summaries. Their `article_summaries.model_name` is `extractive-summarizer-v3` (version `0.3.0`), making them identifiable for the daily maintenance upgrade without a schema migration.
- The existing `article_summaries.model_name` and `model_version` columns record the chosen model and provider. No schema migration is required.
- CI uses mocked provider responses only; it never makes real LLM API calls or writes to the production database.

### Provider quota and model references

- [Groq rate limits](https://console.groq.com/docs/rate-limits) and [supported models](https://console.groq.com/docs/models): free-plan quotas are model-specific and the organization Limits page is authoritative.
- [Gemini API rate limits](https://ai.google.dev/gemini-api/docs/rate-limits), [Gemini API models](https://ai.google.dev/gemini-api/docs/models), and [Google AI Developers Forum confirmation for Flash-Lite free quotas and the 3.5 Flash-Lite replacement](https://discuss.ai.google.dev/t/gemini-3-1-flash-lite-free-tier-stable-api-and-quota-enforcement-clarification/211324). Google says quotas vary by project and model; the live AI Studio rate-limit view is authoritative for your key.
- [OpenRouter free models](https://openrouter.ai/collections/free-models/) and [free-model rate-limit rules](https://openrouter.ai/docs/api-reference/limits): free variants are currently capped at 20 RPM and 50 RPD without at least $10 of purchased credits.
- [NVIDIA NIM Developer Program FAQ](https://docs.api.nvidia.com/nim/docs/product): hosted API access is free for prototyping, while real end-user production use requires an NVIDIA AI Enterprise license.
