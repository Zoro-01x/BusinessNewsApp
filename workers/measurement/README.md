# Wordds measurement

Isolated, best-effort event collection. Neither collector reads or writes the Wordds story database or touches `businessnews-ingest-dispatcher`.

## Event contract

- `POST /events` accepts `{ visitor_id, events: [{ event_type, story_id }] }`.
- Event types are exactly `impression` and `story_open`; story IDs are positive safe integers.
- Visitor IDs are UUID v4.
- Maximum 50 events per batch and 16 KiB per request.
- The Worker assigns the `Asia/Kolkata` event day and server timestamp.
- A partial unique index enforces one impression per visitor/story/IST day.
- A visitor is limited to 120 raw event writes per IST day.
- D1 failures and exhausted caps fail open: the collector returns 204 and never blocks Wordds navigation.
- No IP address, user-agent, or referrer is read or stored.
- Client sends best-effort `sendBeacon` events without a retry queue.

Unconfirmed story IDs remain in raw events. Story-level reporting must use IDs verified against the canonical Wordds feed; all other IDs are excluded from story-level metrics.

## Production

- Worker: `wordds-measurement-production`
- Endpoint: `https://wordds-measurement-production.schristiann85.workers.dev/events`
- Dedicated D1: `wordds-measurement-production`
- D1 ID: `6e449fb2-84b1-4e61-9bd9-3b7e90d657c4`
- Worker source/config: `src/production.js` and `wrangler.production.toml`.
- CORS allows exactly `https://business-news-app.vercel.app`. Vercel preview hosts, Pages preview, wildcard origins, and lookalikes are rejected.
- Worker preview URLs are disabled; the named `workers.dev` endpoint is enabled.

Apply schema to production:
```bash
npx wrangler d1 migrations apply wordds-measurement-production --remote --config workers/measurement/wrangler.production.toml
```

Run the production report after editing the inclusive IST date literals and replacing the sentinel in `confirmed_story_ids` with canonical, verified production story IDs:
```bash
npx wrangler d1 execute wordds-measurement-production --remote --config workers/measurement/wrangler.production.toml --file=workers/measurement/reporting/date-range.sql
```

The report returns distinct visitors, D+1/D+2 returns, confirmed-story impression/open counts and tap rates, plus unverified story-ID counts. Test events must be excluded from production reporting.

## Preview

- Worker: `wordds-measurement-preview`
- Endpoint: `https://wordds-measurement-preview.schristiann85.workers.dev/events`
- Dedicated D1: `wordds-measurement-preview`
- Preview collector permits the production origin plus configured Pages/Vercel preview origins. This broader policy is preview-only.
- Preview frontend must use only the preview collector and preview D1. It must never write to production D1.

Run preview and production CORS tests from this directory:
```bash
npm test
```
