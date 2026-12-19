# BusinessNews

A concise business-news product for entrepreneurs. The web app presents publisher stories with short summaries, topic/source filters, saved stories, notes, and links to original publishers.

## Run locally

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

## Ingestion

The API deployment and the ingestion worker are separate processes. Vercel serverless instances must not be relied on for a continuously running poller.

For an always-on worker container, build `Dockerfile.worker` and configure:

- `BUSINESSNEWS_DB=turso`
- `TURSO_URL`
- `TURSO_TOKEN`

The worker reads `ingestion.poll_interval_minutes` from `config/config.yaml` (currently 1 minute) and runs feed ingestion without the slower content/summary maintenance path. A one-minute setting is a polling target, not a guarantee of instant publisher delivery; RSS publication and cache delays remain outside this app's control.

The worker is not considered live until it is deployed as a persistent service, connected to the production database, and its successful polling cycles are verified. Keep the existing scheduled ingestion in place until that verification is complete to avoid an ingestion gap.

## Preview and release

Changes are developed and tested on a preview branch first. Do not merge to the production branch or promote a production deployment without explicit approval.
