# BusinessNewsApp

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
