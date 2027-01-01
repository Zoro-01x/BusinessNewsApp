# wordds free architecture: snapshot-first public reads

Decided 2027-01-01 after Turso Starter Free blocked SQL reads
(506.22M/500M rows read) and the public feed returned 502. wordds must run
on free tiers until it makes money, and a database quota must never be able
to take the public site down again.

## How it works

```
RSS feeds -> scripts/publish_snapshot.py (GitHub Actions, hourly)
          -> frontend/snapshot.json + functions/_lib/snapshot-data.js
          -> Cloudflare Pages deploy
          -> public GET /stories, /categories, /industries, /sources,
             /stories/{snapshot-id}, sitemap, story SSR
             served from the snapshot with ZERO database calls
```

- The publisher (`.github/workflows/publish-snapshot.yml`, cron `17 * * * *`)
  fetches `data/rss_feeds.txt`, dedupes by URL and normalised headline,
  keeps the newest 300 stories (max 7 days old), and writes excerpts of at
  most 60 words taken from the feed itself — no invented text, no AI calls.
- Safety gate: if fewer than 5 feeds succeed or fewer than 20 stories are
  collected, the publisher exits non-zero and the previous snapshot stays
  live. A bad hour can make the feed stale, never empty.
- The feed header shows "Last updated HH:MM IST" from the
  `X-Snapshot-Generated-At` response header, so staleness is visible.
- Client polling is every 10 minutes (was 3) and only in visible tabs.
- Snapshot story ids start at 900,000,000, so they cannot collide with
  database ids. Saved database stories stay in local storage untouched;
  they simply are not in the snapshot feed.
- The database still owns writes (reports, public notes), admin routes
  (`/reports`, `/owner/notes`) and pre-snapshot story ids. Public notes and
  Relevant News return empty for snapshot stories rather than pretending.
- To return public reads to the database later, remove the
  `handleSnapshot()` call in `functions/[[path]].js`. Nothing else changes.

## What stays paused

Ingestion, Matchmaker, financial/maintenance/audit workflows, Visual QA
and the Cloudflare ingest dispatcher stay disabled until ingestion read
cost is measured safe (B3). The snapshot publisher is the only scheduled
job the public feed needs, and it never touches Turso. The Vercel
deployment still needs pausing/redirecting by Sam — it does not serve the
snapshot.
