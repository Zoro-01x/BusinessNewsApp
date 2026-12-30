# Wordds measurement preview

This is an isolated best-effort event collector. It does not read or write the existing Wordds story database and does not touch `businessnews-ingest-dispatcher`.

## Event contract

- `POST /events` accepts `{ visitor_id, events: [{ event_type, story_id }] }`.
- `event_type` is exactly `impression` or `story_open`; `story_id` is a positive safe integer.
- `visitor_id` must be a UUID v4.
- A batch contains 1–50 events and is limited to 16 KiB.
- The Worker assigns the `Asia/Kolkata` event day and server timestamp.
- A partial unique index enforces one impression per visitor/story/IST day.
- A visitor is limited to 120 raw event rows per IST day. The cap is checked in the same D1 batch as inserts.
- D1 errors and quota failures are swallowed; the collector returns 204 and never blocks feed navigation.
- Only the two explicit Wordds origins are allowed. No wildcard CORS.
- No IP, user-agent, or referrer is read or stored.

Unconfirmed story IDs remain in raw events. Story-level reporting must use a canonical confirmed-ID input list and must exclude IDs not in that list. No story-existence lookup is attempted from this Worker.

## Preview setup

Preview endpoint: `https://wordds-measurement-preview.schristiann85.workers.dev/events` (workers.dev enabled for this Worker only; Worker preview URLs disabled).

Create a dedicated D1 database named `wordds-measurement-preview`, apply `migrations/0001_events.sql`, set its ID in `wrangler.toml`, then deploy this Worker to its own `workers.dev` hostname. This is a preview resource, not a production route. Never change a billing plan or upgrade.

## Test

Run `npm test` from this directory.
